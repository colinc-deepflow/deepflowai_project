from flask import Blueprint, render_template

marketing_bp = Blueprint("marketing", __name__)

@marketing_bp.route("/")
def home():
    return render_template("marketing/index.html")

@marketing_bp.route("/about")
def about():
    return render_template("marketing/about.html")

@marketing_bp.route("/services")
def services():
    return render_template("marketing/services.html")

@marketing_bp.route("/pricing")
def pricing():
    return render_template("marketing/pricing.html")

@marketing_bp.route("/health")
def health():
    return {"status": "ok", "service": "deepflowai_dev"}
