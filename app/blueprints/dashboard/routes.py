from flask import Blueprint, render_template

from app.services.project_service import list_projects

dashboard_bp = Blueprint("dashboard", __name__, url_prefix="/dashboard")

@dashboard_bp.route("/")
def dashboard_home():
    projects = list_projects()
    return render_template("dashboard/index.html", projects=projects)

@dashboard_bp.route("/projects")
def dashboard_projects():
    projects = list_projects()
    return render_template("dashboard/projects.html", projects=projects)
