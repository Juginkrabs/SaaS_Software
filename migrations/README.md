# DB Migrations

Phase 1 prepares the project for a migrations-first workflow.

Existing database:

```bash
python manage.py db stamp 0001_phase1_money_hardening
python manage.py db upgrade
```
