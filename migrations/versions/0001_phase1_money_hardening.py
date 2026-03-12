"""phase1 money hardening baseline"""

from alembic import op
import sqlalchemy as sa

revision = '0001_phase1_money_hardening'
down_revision = None
branch_labels = None
depends_on = None

def _sqlite():
    bind = op.get_bind()
    return bind.dialect.name.lower().startswith('sqlite')

def upgrade():
    if _sqlite():
        return
    targets = [
        ('quote', 'net_total'), ('quote', 'vat_total'), ('quote', 'gross_total'),
        ('quote_line', 'qty'), ('quote_line', 'unit_price_net'), ('quote_line', 'vat_rate'), ('quote_line', 'net'), ('quote_line', 'vat'), ('quote_line', 'gross'),
        ('invoice', 'net_total'), ('invoice', 'vat_total'), ('invoice', 'gross_total'), ('invoice', 'amount_paid'), ('invoice', 'discount_percent'), ('invoice', 'fx_rate'),
        ('invoice_line', 'qty'), ('invoice_line', 'unit_price_net'), ('invoice_line', 'vat_rate'), ('invoice_line', 'net'), ('invoice_line', 'vat'), ('invoice_line', 'gross'),
        ('expense', 'total_amount'), ('expense_line', 'quantity'), ('expense_line', 'unit_price_net'), ('expense_line', 'net_amount'), ('expense_line', 'vat_rate'), ('expense_line', 'vat_amount'), ('expense_line', 'gross_amount'),
        ('income_entry', 'amount_gross'), ('transaction', 'amount'), ('bank_movement', 'amount'),
        ('ledger_entry', 'debit'), ('ledger_entry', 'credit'), ('ledger_entry', 'tax_rate'),
        ('vat_period', 'output_vat'), ('vat_period', 'input_vat'), ('vat_period', 'payable'),
    ]
    for table_name, column_name in targets:
        try:
            scale = 4 if any(k in column_name for k in ('rate', 'qty', 'quantity', 'percent')) else 2
            op.alter_column(
                table_name,
                column_name,
                existing_type=sa.Float(),
                type_=sa.Numeric(14, scale, asdecimal=False)
            )
        except Exception:
            pass

def downgrade():
    if _sqlite():
        return
    targets = [
        ('quote', 'net_total'), ('quote', 'vat_total'), ('quote', 'gross_total'),
        ('quote_line', 'qty'), ('quote_line', 'unit_price_net'), ('quote_line', 'vat_rate'), ('quote_line', 'net'), ('quote_line', 'vat'), ('quote_line', 'gross'),
        ('invoice', 'net_total'), ('invoice', 'vat_total'), ('invoice', 'gross_total'), ('invoice', 'amount_paid'), ('invoice', 'discount_percent'), ('invoice', 'fx_rate'),
        ('invoice_line', 'qty'), ('invoice_line', 'unit_price_net'), ('invoice_line', 'vat_rate'), ('invoice_line', 'net'), ('invoice_line', 'vat'), ('invoice_line', 'gross'),
        ('expense', 'total_amount'), ('expense_line', 'quantity'), ('expense_line', 'unit_price_net'), ('expense_line', 'net_amount'), ('expense_line', 'vat_rate'), ('expense_line', 'vat_amount'), ('expense_line', 'gross_amount'),
        ('income_entry', 'amount_gross'), ('transaction', 'amount'), ('bank_movement', 'amount'),
        ('ledger_entry', 'debit'), ('ledger_entry', 'credit'), ('ledger_entry', 'tax_rate'),
        ('vat_period', 'output_vat'), ('vat_period', 'input_vat'), ('vat_period', 'payable'),
    ]
    for table_name, column_name in targets:
        try:
            scale = 4 if any(k in column_name for k in ('rate', 'qty', 'quantity', 'percent')) else 2
            op.alter_column(
                table_name,
                column_name,
                existing_type=sa.Numeric(14, scale, asdecimal=False),
                type_=sa.Float()
            )
        except Exception:
            pass
