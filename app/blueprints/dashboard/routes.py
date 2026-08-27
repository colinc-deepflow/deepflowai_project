from flask import Blueprint, render_template

from app.services.project_service import list_projects
from app.security import require_admin

dashboard_bp = Blueprint("dashboard", __name__, url_prefix="/dashboard")

@dashboard_bp.route("/")
@require_admin
def dashboard_home():
    projects = list_projects()
    return render_template("dashboard/index.html", projects=projects)

@dashboard_bp.route("/projects")
@require_admin
def dashboard_projects():
    projects = list_projects()
    return render_template("dashboard/projects.html", projects=projects)
