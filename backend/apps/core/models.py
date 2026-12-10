"""Core has no models yet.

This module must exist: Django emits `post_migrate` only for apps that have a models module
(django.core.management.sql.emit_post_migrate_signal). Core's post_migrate handler grants the runtime role
its privileges on tables created before core's own migration (django_migrations, for one). Without this
file the privilege reconciliation silently never runs; tests/core/test_db_privileges.py fails if that
regresses.
"""
