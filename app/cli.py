import click
from werkzeug.security import generate_password_hash

from . import ops, services
from .extensions import db
from .models import UserAccount


def register_cli(app):
    @app.cli.command("init-owner")
    def init_owner():
        """Create the default owner (Admin/Admin) if setup has not completed. Idempotent."""
        click.echo("Owner created." if services.bootstrap_owner() else "Setup already complete; nothing changed.")

    @app.cli.command("create-developer")
    @click.option("--username", prompt=True)
    @click.password_option(confirmation_prompt=True)
    def create_developer(username, password):
        """Create the single developer account (sees only Settings; manages accounts, WhatsApp setup and AI limits)."""
        try:
            dev = services.create_developer(username, password)
        except ValueError as e:
            raise click.ClickException(str(e))
        click.echo(f"Developer account {dev.account_code} created.")

    @app.cli.command("reset-owner-password")
    @click.password_option(confirmation_prompt=True)
    def reset_owner_password(password):
        """Recover owner access from the server console."""
        owner = UserAccount.query.filter_by(role="owner").first()
        if not owner:
            raise click.ClickException("No owner exists. Run: flask init-owner")
        if len(password) < 8:
            raise click.ClickException("Use at least 8 characters.")
        owner.password_hash = generate_password_hash(password)
        owner.must_change_password, owner.failed_attempts, owner.locked_until = False, 0, None
        owner.session_version += 1
        services.audit("system.owner_password_reset_cli", None, "account", owner.account_code)
        db.session.commit()
        click.echo("Owner password updated.")

    @app.cli.command("check-config")
    def check_config():
        """Validate the installation (database, migrations, folders, integrations)."""
        bad = 0
        for level, item, msg in ops.config_report(app):
            click.echo(f"[{level.upper():5}] {item}: {msg}")
            bad += level == "error"
        raise SystemExit(1 if bad else 0)

    @app.cli.command("backup")
    @click.option("--out", default="backups", show_default=True, help="Folder for the backup files.")
    def backup(out):
        """Back up the database (pg_dump) and uploaded media, with checksums."""
        try:
            manifest, dump = ops.backup(out)
        except RuntimeError as e:
            raise click.ClickException(str(e))
        click.echo(f"Backup written: {dump}" + (f" and {manifest['media']}" if manifest["media"] else ""))

    @app.cli.command("restore")
    @click.argument("dump", type=click.Path(exists=True, dir_okay=False))
    @click.option("--yes", is_flag=True, help="Confirm that existing data will be replaced.")
    def restore(dump, yes):
        """Restore a backup into DATABASE_URL (replaces existing data)."""
        if not yes:
            raise click.ClickException("Restoring replaces the current data. Re-run with --yes after making a fresh backup.")
        try:
            ops.restore(dump, media_dir=app.config["MEDIA_DIR"])
        except RuntimeError as e:
            raise click.ClickException(str(e))
        click.echo("Restore complete. Run `flask --app run db upgrade` if the backup came from an older version.")

    @app.cli.command("rebuild-agent-analytics")
    @click.option("--reset", is_flag=True, help="Clear and rebuild derived property inquiries from stored messages.")
    def rebuild_agent_analytics(reset):
        """Rebuild derived agent analytics (property inquiries and checkpoints) from stored messages."""
        from . import agents_data

        res = agents_data.rebuild_analytics_from_messages(reset=reset)
        click.echo(
            f"Scanned {res['messages_scanned']} message(s): "
            f"{res['inquiries_created']} inquiry(ies) created, {res['inquiries_replied']} replied."
        )

    @app.cli.command("backfill-assigned-reach")
    @click.option("--dry-run", is_flag=True, help="Report how many past inquiries would be backfilled without writing.")
    def backfill_assigned_reach(dry_run):
        """Backfill client_property_records for past inquiries that fall inside an assignment window."""
        from . import assigned_reach

        res = assigned_reach.backfill_assigned_reach(dry_run=dry_run)
        mode = "[dry-run] " if res["dry_run"] else ""
        click.echo(
            f"{mode}Scanned {res['inquiries_scanned']} inquiry(ies): "
            f"{res['matched_assignments']} matched assignment window(s), "
            f"{res['records_created']} record(s) created, {res['skipped_existing']} already existed."
        )

    @app.cli.command("rescan-message-phones")
    @click.option("--force", is_flag=True, help="Re-evaluate all messages even if scanner_version already matches.")
    def rescan_message_phones(force):
        """Re-scan stored messages for Egyptian phone numbers when scanner_version changes."""
        from . import phone_scanner

        res = phone_scanner.rescan_messages(force=force)
        click.echo(
            f"Phone scanner v{res['scanner_version']}: scanned {res['scanned']} message(s), "
            f"flagged {res['flagged']}, updated {res['updated']}."
        )
