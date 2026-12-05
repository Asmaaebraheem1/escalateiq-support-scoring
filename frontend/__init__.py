"""Templates and static assets that ship in the repo.

The HTTP blueprint sets ``template_folder`` / ``static_folder`` from the app
factory, which points at ``../frontend``. This package exists so the templates
are a first-class part of the frontend tree instead of a hidden ``app/`` folder.
"""
