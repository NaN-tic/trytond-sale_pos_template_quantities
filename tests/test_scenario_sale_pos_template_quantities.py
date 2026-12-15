import unittest
from decimal import Decimal

from proteus import Model, Wizard
from trytond.modules.account.tests.tools import (create_chart,
                                                 create_fiscalyear, create_tax,
                                                 get_accounts)
from trytond.modules.account_invoice.tests.tools import (
    create_payment_term, set_fiscalyear_invoice_sequences)
from trytond.modules.company.tests.tools import create_company, get_company
from trytond.modules.product_variant.tests.tools import create_attributes
from trytond.modules.sale_shop.tests.tools import create_shop
from trytond.tests.test_tryton import drop_db
from trytond.tests.tools import activate_modules, set_user


class TestSalePosTemplateQuantities(unittest.TestCase):

    def setUp(self):
        drop_db()
        super().setUp()

    def tearDown(self):
        drop_db()
        super().tearDown()

    def test(self):

        # Install account_invoice
        config = activate_modules(
            ['sale_pos_template_quantities', 'product_price_list_formula'])

        # Create company
        _ = create_company()
        company = get_company()

        # Reload the context
        User = Model.get('res.user')
        config._context = User.get_preferences(True, config.context)

        # Create fiscal year
        fiscalyear = set_fiscalyear_invoice_sequences(
            create_fiscalyear(company))
        fiscalyear.click('create_period')

        # Create chart of accounts
        _ = create_chart(company)
        accounts = get_accounts(company)
        revenue = accounts['revenue']
        expense = accounts['expense']

        # Create tax
        tax = create_tax(Decimal('.10'))
        tax.save()

        # Create parties
        Party = Model.get('party.party')
        customer = Party(name='Customer')
        customer.save()

        # Create attributes
        Attribute = Model.get('product.attribute')
        attributes = create_attributes()

        # Create account category
        ProductCategory = Model.get('product.category')
        account_category = ProductCategory(name="Account Category")
        account_category.accounting = True
        account_category.account_expense = expense
        account_category.account_revenue = revenue
        account_category.customer_taxes.append(tax)
        account_category.save()

        # Create Price List Category
        PriceListCategory = Model.get('product.price_list.category')
        price_list_category = PriceListCategory(name='Default')
        price_list_category.save()

        # Create product
        ProductUom = Model.get('product.uom')
        unit, = ProductUom.find([('name', '=', 'Unit')])
        ProductTemplate = Model.get('product.template')
        template = ProductTemplate()
        template.name = 'product'
        template.default_uom = unit
        template.type = 'goods'
        template.salable = True
        template.list_price = Decimal('10')
        template.cost_price_method = 'fixed'
        template.account_category = account_category
        template.price_list_category = price_list_category
        attributes = Attribute.find()

        for attribute in attributes:
            template.attributes.append(attribute)

        template.save()
        ProductTemplate.generate_variants([template.id], config.context)

        # Create payment term
        payment_term = create_payment_term()
        payment_term.save()

        # Create Product Price List
        PriceList = Model.get('product.price_list')
        price_list = PriceList(name='Default')
        price_list_line = price_list.lines.new()
        price_list_line.formula = 'product.list_price_used'
        price_list_line.price_list_category = price_list_category
        price_list.save()

        # Create Sale Shop
        shop = create_shop(payment_term, price_list)
        shop.save()

        # Save Sale Shop User
        User = Model.get('res.user')
        user, = User.find([])
        user.shops.append(shop)
        user.shop = shop
        user.save()
        set_user(user)

        # Create a sale
        Sale = Model.get('sale.sale')
        sale = Sale()
        sale.party = customer
        sale.payment_term = payment_term
        sale_line = sale.lines.new()
        sale_line.template = template
        sale_line.quantity = 2.0
        sale.save()
        sale.reload()

        # Set a quantity for the Red/Large variant
        sale_line, = [line for line in sale.lines
            if line.template == template]
        large, = [value for attribute in attributes
            if attribute.code == 'sizes'
            for value in attribute.values if value.code == 'L']
        with config.set_context(
                active_model='sale.line', active_id=sale_line.id,
                active_ids=[sale_line.id]):
            set_quantities = Wizard(
                'sale_pos.set_quantities', [sale_line], config=config)
            red_line, = [line for line in set_quantities.form.lines
                if line.attribute_value_x.code == 'R']
            setattr(red_line, 'attribute_value_y_%d' % large.id, 2)
            set_quantities.execute('set_')

        sale.reload()
        sale_line, = [line for line in sale.lines
            if line.template == template]
        self.assertEqual(sale_line.quantity, 2)
        child_line, = sale_line.template_childs
        self.assertEqual(child_line.quantity, 2)
        self.assertEqual(
            {value.code for value in child_line.product.attribute_values},
            {'R', 'L'})

        # Add a new size and generate its variants
        sizes, = [attribute for attribute in attributes
            if attribute.code == 'sizes']
        sizes.values.new(name='Small', code='S')
        sizes.save()
        sizes.reload()
        small, = [value for value in sizes.values if value.code == 'S']
        template.click('generate_variants')

        # Proteus caches model field definitions like a real client. Reload
        # the wizard models to receive the new dynamic size field.
        Model.reset(
            config, 'sale_pos.set_quantities.start',
            'sale_pos.set_quantities.start.line')

        # Set a quantity for the new Black/Small variant
        sale.reload()
        sale_line, = [line for line in sale.lines
            if line.template == template]
        with config.set_context(
                active_model='sale.line', active_id=sale_line.id,
                active_ids=[sale_line.id]):
            set_quantities = Wizard(
                'sale_pos.set_quantities', [sale_line], config=config)
            black_line, = [line for line in set_quantities.form.lines
                if line.attribute_value_x.code == 'B']
            setattr(black_line, 'attribute_value_y_%d' % small.id, 3)
            set_quantities.execute('set_')

        sale.reload()
        sale_line, = [line for line in sale.lines
            if line.template == template]
        self.assertEqual(sale_line.quantity, 5)
        quantities = {
            frozenset(value.code
                for value in line.product.attribute_values): line.quantity
            for line in sale_line.template_childs}
        self.assertEqual(quantities, {
                frozenset({'R', 'L'}): 2,
                frozenset({'B', 'S'}): 3,
                })
