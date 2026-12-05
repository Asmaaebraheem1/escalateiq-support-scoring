"""Sign up, sign in, invites, workspace switching."""

from __future__ import annotations

from flask import Blueprint, flash, g, redirect, render_template, request, session, url_for

from web.context import switch_workspace
from web.security import HttpError, login_required, login_session, logout_session
from models import Invite
from services import auth_service

bp = Blueprint("auth", __name__)


@bp.route("/login", methods=["GET", "POST"])
def login():
    if request.method == "POST":
        try:
            user, tenant, role = auth_service.authenticate(
                request.form.get("email", ""), request.form.get("password", "")
            )
        except auth_service.AuthError as exc:
            flash(str(exc), "error")
            return render_template("auth/login.html"), 400
        login_session(user.id, tenant.id if tenant else None)
        flash(f"أهلاً {user.name}", "ok")
        target = "platform.overview" if user.is_platform_admin else "inbox.desk"
        if tenant is None and not user.is_platform_admin:
            target = "auth.onboarding"
        return redirect(request.args.get("next") or url_for(target))
    return render_template("auth/login.html")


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
        flash("تم إنشاء مساحة العمل، عندك 14 يوم تجربة كاملة.", "ok")
        return redirect(url_for("auth.onboarding"))
    return render_template("auth/signup.html")


@bp.get("/onboarding")
@login_required
def onboarding():
    return render_template("auth/onboarding.html")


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
    flash("انضممت للفريق.", "ok")
    return redirect(url_for("inbox.desk"))


@bp.post("/logout")
def logout():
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
