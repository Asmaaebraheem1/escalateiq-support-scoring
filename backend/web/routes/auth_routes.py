"""Sign up, sign in, invites, password reset, workspace switching.

Every state change here writes an audit row. That is not decoration: this file
is the front door, and «who logged in from where, and who failed» is the first
question asked after an incident.
"""

from __future__ import annotations

from flask import (
    Blueprint,
    current_app,
    flash,
    g,
    redirect,
    render_template,
    request,
    session,
    url_for,
)

from models import Invite
from services import audit_service, auth_service
from web.context import switch_workspace
from web.security import (
    HttpError,
    login_rate_limited,
    login_required,
    login_session,
    logout_session,
    reset_rate_limits,
)

bp = Blueprint("auth", __name__)


@bp.route("/login", methods=["GET", "POST"])
def login():
    if request.method == "POST":
        email = request.form.get("email", "")
        if login_rate_limited(email):
            audit_service.record("login_failed", meta={"reason": "rate_limited"})
            flash("محاولات كثيرة. استنى 5 دقايق وجرّب تاني.", "error")
            return render_template("auth/login.html"), 429
        try:
            user, tenant, role = auth_service.authenticate(
                email, request.form.get("password", "")
            )
        except auth_service.AuthError as exc:
            audit_service.record(
                "login_failed", meta={"email": email.strip().lower()[:190]}
            )
            flash(str(exc), "error")
            return render_template("auth/login.html"), 400

        login_session(user.id, tenant.id if tenant else None)
        audit_service.record(
            "login",
            tenant_id=tenant.id if tenant else None,
            user_id=user.id,
            meta={"role": role},
        )
        flash(f"أهلاً {user.name}", "ok")
        # Land each role where its work actually starts. An agent who is dropped
        # on the manager's inbox sees everything and assumes there is one
        # account for everybody.
        if user.is_platform_admin:
            target = "platform.overview"
        elif role == "supervisor":
            target = "inbox.supervisor"
        elif tenant is None:
            target = "auth.onboarding"
        else:
            target = "inbox.desk"
        return redirect(request.args.get("next") or url_for(target))
    return render_template("auth/login.html")


@bp.route("/agent", methods=["GET", "POST"])
def agent_login():
    """The agents' own front door, separate from the manager's login.

    Same credentials and the same session machinery — a different page, its own
    wording, and a hard stop for anyone who is not a frontline agent in at
    least one workspace.
    """
    if request.method == "POST":
        email = request.form.get("email", "")
        if login_rate_limited(email):
            audit_service.record("login_failed", meta={"reason": "rate_limited"})
            flash("محاولات كثيرة. استنى 5 دقايق وجرّب تاني.", "error")
            return render_template("auth/agent_login.html", prefilled_email=email), 429
        try:
            user, tenant, role = auth_service.authenticate(
                email, request.form.get("password", "")
            )
        except auth_service.AuthError as exc:
            audit_service.record(
                "login_failed", meta={"email": email.strip().lower()[:190]}
            )
            flash(str(exc), "error")
            return render_template("auth/agent_login.html", prefilled_email=email), 400

        if role not in {"agent", "supervisor"}:
            # A manager who lands here by mistake is sent to the manager login
            # instead of being silently granted the agent desk.
            audit_service.record(
                "login_failed",
                meta={"email": email.strip().lower()[:190], "reason": "not_field_staff"},
            )
            flash("الحساب ده مش حساب موظف. ادخل من صفحة دخول المدير.", "error")
            return render_template("auth/agent_login.html", prefilled_email=email), 403

        login_session(user.id, tenant.id if tenant else None)
        audit_service.record(
            "login",
            tenant_id=tenant.id if tenant else None,
            user_id=user.id,
            meta={"role": role, "via": "agent_portal"},
        )
        flash(f"أهلاً {user.name}", "ok")
        return redirect(url_for("inbox.desk"))

    return render_template("auth/agent_login.html")


@bp.route("/signup", methods=["GET", "POST"])
def signup():
    if request.method == "POST":
        try:
            user, tenant, _membership = auth_service.register_user(
                request.form.get("email", ""),
                request.form.get("password", ""),
                request.form.get("name", ""),
                request.form.get("company", ""),
                request.form.get("sector", "telecom"),
            )
        except auth_service.AuthError as exc:
            flash(str(exc), "error")
            return render_template("auth/signup.html"), 400
        login_session(user.id, tenant.id)
        audit_service.record(
            "signup",
            tenant_id=tenant.id,
            user_id=user.id,
            meta={"company": tenant.slug, "sector": tenant.sector},
        )
        flash("تم إنشاء مساحة العمل، عندك 14 يوم تجربة كاملة.", "ok")
        return redirect(url_for("auth.onboarding"))
    return render_template("auth/signup.html")


@bp.get("/onboarding")
@login_required
def onboarding():
    return render_template("auth/onboarding.html")


# --------------------------------------------------------------------------- #
# Password reset
# --------------------------------------------------------------------------- #
@bp.route("/forgot", methods=["GET", "POST"])
def forgot():
    """Request a reset link.

    There is no mailer in this deployment, so when ``EXPOSE_RESET_LINK`` is on
    the link is shown on the page instead of emailed. Turn it off for anything
    real and wire ``auth_service.request_password_reset`` to a mailer.
    """
    reset_link = None
    if request.method == "POST":
        email = (request.form.get("email") or "").strip().lower()
        if login_rate_limited(email):
            flash("محاولات كثيرة. استنى شوية وجرّب تاني.", "error")
            return render_template("auth/forgot.html"), 429

        issued = auth_service.request_password_reset(email)
        audit_service.record(
            "password_reset_requested",
            user_id=issued["user"].id if issued else None,
            meta={"email": email, "found": bool(issued)},
        )
        # Same message either way: this endpoint must not leak which emails exist.
        flash("لو البريد ده مسجل عندنا، هتلاقي رابط استعادة صالح ساعتين.", "ok")
        if issued and current_app.config.get("EXPOSE_RESET_LINK"):
            reset_link = url_for("auth.reset", token=issued["token"], _external=False)
    return render_template("auth/forgot.html", reset_link=reset_link)


@bp.route("/reset/<token>", methods=["GET", "POST"])
def reset(token: str):
    if request.method == "POST":
        try:
            user = auth_service.reset_password(
                token, new_password=request.form.get("password", "")
            )
        except auth_service.AuthError as exc:
            flash(str(exc), "error")
            return render_template("auth/reset.html", token=token), 400
        audit_service.record("password_reset_requested", user_id=user.id, meta={"done": True})
        flash("تم تغيير كلمة المرور. سجّل دخول.", "ok")
        return redirect(url_for("auth.login"))
    return render_template("auth/reset.html", token=token)


# --------------------------------------------------------------------------- #
# Invites
# --------------------------------------------------------------------------- #
@bp.get("/invite/<token>")
def invite(token: str):
    row = Invite.query.filter_by(token=token).first()
    if row is None:
        raise HttpError("الدعوة غير صالحة", 404, "invite_not_found")
    return render_template("auth/invite.html", invite=row)


@bp.post("/invite/<token>")
def accept_invite(token: str):
    try:
        user, tenant = auth_service.accept_invite(
            token,
            name=request.form.get("name", ""),
            password=request.form.get("password", ""),
        )
    except auth_service.AuthError as exc:
        flash(str(exc), "error")
        return redirect(url_for("auth.invite", token=token))
    login_session(user.id, tenant.id)
    audit_service.record(
        "invite_accepted", tenant_id=tenant.id, user_id=user.id, meta={"token_used": True}
    )
    flash("انضممت للفريق.", "ok")
    return redirect(url_for("inbox.desk"))


# --------------------------------------------------------------------------- #
# Account (self-service password change)
# --------------------------------------------------------------------------- #
@bp.route("/account", methods=["GET", "POST"])
@login_required
def account():
    if request.method == "POST":
        try:
            auth_service.change_password(
                g.user,
                current=request.form.get("current", ""),
                new=request.form.get("new", ""),
            )
        except auth_service.AuthError as exc:
            flash(str(exc), "error")
            return render_template("auth/account.html"), 400
        audit_service.record(
            "password_changed",
            tenant_id=g.get("tenant_id"),
            user_id=g.user.id,
        )
        flash("تم تغيير كلمة المرور.", "ok")
        return redirect(url_for("auth.account"))
    return render_template("auth/account.html")


@bp.post("/logout")
def logout():
    user_id = g.get("user").id if g.get("user") else None
    tenant_id = g.get("tenant_id")
    if user_id is not None:
        audit_service.record("logout", tenant_id=tenant_id, user_id=user_id)
        reset_rate_limits()
    logout_session()
    flash("تم تسجيل الخروج.", "ok")
    return redirect(url_for("public.landing"))


@bp.post("/workspace/<int:tenant_id>/switch")
@login_required
def switch(tenant_id: int):
    if not switch_workspace(tenant_id):
        raise HttpError("لا تملك وصول لهذه المساحة", 404, "not_found")
    return redirect(url_for("inbox.desk"))


@bp.get("/lang/<code>")
def set_language(code: str):
    if code in {"ar", "en"}:
        session["locale"] = code
        if g.get("user") is not None:
            g.user.locale = code
    return redirect(request.referrer or url_for("public.landing"))
