import click

from .extensions import db
from .models import AdminUser, PlaceType


def register_cli(app):
    @app.cli.command("create-admin")
    @click.option("--username", required=True, help="Admin username.")
    @click.option("--password", default=None, help="Password; omit to be prompted securely.")
    def create_admin(username, password):
        """Create an admin account; no account is seeded automatically."""
        username = username.strip()
        if not username:
            raise click.ClickException("Username cannot be empty.")
        if AdminUser.query.filter_by(username=username).first():
            raise click.ClickException("That username already exists.")
        password = password or click.prompt("Password", hide_input=True, confirmation_prompt=True)
        try:
            user = AdminUser(username=username)
            user.set_password(password)
        except ValueError as exc:
            raise click.ClickException(str(exc)) from exc
        db.session.add(user)
        db.session.commit()
        click.echo(f"Created admin user: {username}")

    @app.cli.command("create-place-type")
    @click.option("--key", required=True, help="Stable key, e.g. vet_clinic.")
    @click.option("--label", required=True, help="Human-readable label.")
    def create_place_type(key, label):
        """Create a database-backed place type; no types are seeded automatically."""
        key = key.strip().lower()
        label = label.strip()
        if not key or not label:
            raise click.ClickException("Key and label cannot be empty.")
        if PlaceType.query.filter_by(key=key).first():
            raise click.ClickException("That place type key already exists.")
        db.session.add(PlaceType(key=key, label=label))
        db.session.commit()
        click.echo(f"Created place type: {key}")
