import os
from flask import Flask
from .config import load_env
from .db import DB
from .jobs import Jobs


def create_app(data_dir=None):
    root = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
    load_env(os.path.join(root, ".env"))
    app = Flask(__name__)
    data = data_dir or os.environ.get("DATA_DIR") or os.path.join(root, "instance")
    for sub in ("evidence", "uploads"):
        os.makedirs(os.path.join(data, sub), exist_ok=True)
    limit = int(os.environ.get("MAX_UPLOAD_MB", 200))
    app.config.update(DATA_DIR=data, MAX_CONTENT_LENGTH=limit * 1024 * 1024, MAX_UPLOAD_MB=limit)
    app.config["DB"] = DB(os.path.join(data, "veriscope.db"))
    app.config["JOBS"] = Jobs(int(os.environ.get("MAX_PARALLEL_JOBS", 2)))
    from .routes import bp
    app.register_blueprint(bp)
    return app
