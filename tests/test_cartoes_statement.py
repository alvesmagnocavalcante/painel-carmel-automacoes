"""Leitura da fatura e controles de conciliação sem acesso ao Itaú."""

from datetime import date, timedelta
from decimal import Decimal
from io import BytesIO
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import MagicMock, patch

import flet as ft
from openpyxl import load_workbook

from automations.cartoes_credito.bank_panel import main as build_bank_panel
from automations.cartoes_credito.export import export_statement
from automations.cartoes_credito.reconciliation import (
    CARD_CHARGE_STATUS, MANUAL_FOUND_STATUS, BankReview, allocate, classify_transaction,
    filter_transactions, is_card_charge, launch_state, same_day_groups, suggest_matches,
)
from automations.cartoes_credito.statement import BankStatement, BankTransaction, parse_rows, parse_statement
from automations.cartoes_credito.store import CardStore
from tests.test_cartoes import payment as base_payment, walk


def payment(**changes):
    # Launches default to a date after the purchases: earlier ones belong to past statements.
    changes.setdefault("launch_date", date(2026, 11, 28))
    return base_payment(**changes)
from portal.theme import DARK


def statement_rows():
    rows = [[None] * 11 for _ in range(30)]
    rows[2][0] = "MAGNA PRAIA HOTEL LTDA"
    rows[5][0] = "ITAU EMPRESAS VISA - cartão mascarado"
    rows[8][2] = date(2026, 10, 11)
    rows[12][0], rows[13][0] = "Lançamentos nacionais", "Lançamentos internacionais"
    rows[14][0], rows[15][0] = "Total de produtos, serviços e encargos", "Total da fatura"
    rows[12][10], rows[13][10], rows[14][10], rows[15][10] = 90, 50, 0, 140
    rows[20][0] = "TITULAR - FINAL 407505******1528"
    rows[22][0] = "Lançamentos nacionais"
    rows[23][0], rows[23][2], rows[23][10] = date(2026, 9, 1), "COMPRA", 100
    rows[24][0], rows[24][2], rows[24][10] = date(2026, 9, 2), "ESTORNO", -10
    rows[25][0] = "Total de lançamentos nacionais"
    rows[26][0] = "Lançamentos internacionais"
    rows[27][0], rows[27][2], rows[27][10] = date(2026, 9, 3), "COMPRA EXTERIOR", 50
    rows[28][0] = "Total de lançamentos internacionais"
    return [tuple(row) for row in rows]


class StatementTests(TestCase):
    def test_parser_keeps_transactions_and_reconciles_summary(self):
        result = parse_rows(statement_rows())
        self.assertEqual(len(result.transactions), 3)
        self.assertEqual(result.total, Decimal("140.00"))
        self.assertEqual(result.transactions[0].card_last_four, "1528")
        self.assertEqual(result.transactions[1].amount, Decimal("-10.00"))
        self.assertEqual(result.transactions[2].category, "Internacional")

    def test_parser_rejects_incomplete_extraction_and_bad_file(self):
        rows = statement_rows()
        rows[12] = (*rows[12][:10], 91)
        with self.assertRaisesRegex(ValueError, "subtotais"):
            parse_rows(rows)
        with self.assertRaisesRegex(ValueError, "inválida"):
            parse_statement(b"not an xlsx")

    def test_parser_accepts_summary_without_international_section(self):
        rows = [list(row) for row in statement_rows()]
        rows[13] = [None] * 11
        rows[15][10] = 90
        rows[26] = [None] * 11
        rows[27] = [None] * 11
        rows[28] = [None] * 11
        rows.insert(11, [None] * 11)

        result = parse_rows([tuple(row) for row in rows])

        self.assertEqual(result.total, Decimal("90.00"))
        self.assertEqual(len(result.transactions), 2)

    def test_transaction_filters_only_change_visible_rows(self):
        statement = parse_rows(statement_rows())
        fee = BankTransaction(30, date(2026, 9, 4), "ANUIDADE", Decimal("20.50"),
                              "TITULAR", "1528", "Nacional")
        transactions = (*statement.transactions, fee)
        matched = payment(company="MAGNA PRAIA", amount=Decimal("100"))
        other_company = payment(company="CARMEL TAÍBA", amount=Decimal("50"))
        rows = (matched, other_company)
        self.assertEqual(filter_transactions(transactions, rows, "MAGNA PRAIA", "Todos"), transactions)
        self.assertEqual(filter_transactions(transactions, rows, "MAGNA PRAIA",
                                             "Com lançamento na busca"), (transactions[0],))
        self.assertEqual(filter_transactions(transactions, rows, "MAGNA PRAIA",
                                             "Sem lançamento na busca"), transactions[1:])
        self.assertEqual(filter_transactions(transactions, rows, "MAGNA PRAIA", "Encargos"), (fee,))
        self.assertEqual(filter_transactions(transactions, rows, "Todos", "Sem lançamento na busca"), ())

    def test_unapproved_candidate_is_visible_but_not_counted_as_launched(self):
        transaction = BankTransaction(40, date(2026, 11, 21), "PIAUI PLASTI-CT",
                                      Decimal("30"), "TITULAR", "0684", "Nacional")
        pending = payment(company="CM SERVICOS", amount=Decimal("30"),
                          approval_status="Não Aprovado")
        self.assertEqual(filter_transactions((transaction,), (pending,), "CM SERVICOS",
                                             "Sem aprovação na busca"), (transaction,))
        self.assertEqual(filter_transactions((transaction,), (pending,), "CM SERVICOS",
                                             "Com lançamento na busca"), ())
        # It exists in CMFlex: never reported as "not launched".
        self.assertEqual(filter_transactions((transaction,), (pending,), "CM SERVICOS",
                                             "Sem lançamento na busca"), ())
        with self.assertRaisesRegex(ValueError, "ainda não está aprovado"):
            classify_transaction(transaction, "Conferido", "", pending.key, (pending,),
                                 "CM SERVICOS", {})

    def test_suggestions_are_only_candidates_and_confirmation_is_guarded(self):
        transaction = BankTransaction(24, date(2026, 9, 1), "COMPRA", Decimal("100"), "TITULAR", "1528", "Nacional")
        good = payment(document_id=10, company="MAGNA PRAIA", amount=Decimal("100"), launch_date=date(2026, 9, 20))
        late = payment(document_id=11, company="MAGNA PRAIA", amount=Decimal("100"), launch_date=date(2026, 9, 1) + timedelta(days=61))
        wrong = payment(document_id=12, company="MAGNA PRAIA", amount=Decimal("99"))
        rows = (good, late, wrong)
        self.assertEqual(suggest_matches(transaction, rows, "MAGNA PRAIA"), (good, late))
        self.assertEqual(suggest_matches(transaction, rows, "Todos"), ())
        with self.assertRaisesRegex(ValueError, "Associe"):
            classify_transaction(transaction, "Conferido", "", None, rows, "MAGNA PRAIA", {})
        with self.assertRaisesRegex(ValueError, "diverge"):
            classify_transaction(transaction, "Conferido", "", wrong.key, rows, "MAGNA PRAIA", {})
        review = classify_transaction(transaction, "Conferido", "", good.key, rows, "MAGNA PRAIA", {})
        self.assertEqual(review, BankReview("Conferido", "", good.key))
        with self.assertRaisesRegex(ValueError, "já está vinculado"):
            classify_transaction(BankTransaction(25, transaction.purchase_date, "OUTRA", transaction.amount,
                                                "TITULAR", "1528", "Nacional"),
                                 "Conferido", "", good.key, rows, "MAGNA PRAIA", {24: review})

    def test_card_charge_is_confirmed_without_internal_payment_only_after_review(self):
        fee = BankTransaction(24, date(2026, 8, 30), "ANUIDADE DIFERENCI09/12",
                              Decimal("20.50"), "TITULAR", "1528", "Nacional")
        normal = BankTransaction(25, fee.purchase_date, "COMPRA", fee.amount,
                                 fee.cardholder, fee.card_last_four, fee.category)
        self.assertTrue(is_card_charge(fee))
        self.assertTrue(is_card_charge(BankTransaction(26, fee.purchase_date, "IOF COMPRA INTERNACIONAL",
                                                     fee.amount, fee.cardholder, fee.card_last_four, fee.category)))
        self.assertTrue(is_card_charge(BankTransaction(27, fee.purchase_date, "JUROS DO CARTÃO",
                                                     fee.amount, fee.cardholder, fee.card_last_four, "Encargo")))
        self.assertFalse(is_card_charge(normal))
        self.assertEqual(classify_transaction(fee, CARD_CHARGE_STATUS, "", None, (), "MAGNA PRAIA", {}),
                         BankReview(CARD_CHARGE_STATUS))
        with self.assertRaisesRegex(ValueError, "Apenas anuidades"):
            classify_transaction(normal, CARD_CHARGE_STATUS, "", None, (), "MAGNA PRAIA", {})
        linked = payment(amount=fee.amount, company="MAGNA PRAIA")
        with self.assertRaisesRegex(ValueError, "Desmarque"):
            classify_transaction(fee, CARD_CHARGE_STATUS, "", linked.key, (linked,), "MAGNA PRAIA", {})

        statement = BankStatement("MAGNA PRAIA", date(2026, 10, 11), fee.amount, (fee,))
        sheet = load_workbook(BytesIO(export_statement(statement, {24: BankReview(CARD_CHARGE_STATUS)}, ()))).active
        self.assertEqual(sheet["N2"].value, CARD_CHARGE_STATUS)
        self.assertIsNone(sheet["I2"].value)
        self.assertEqual(sheet["G3"].value, "=SUM(G2:G2)")
        self.assertEqual(sheet["G4"].value, 20.5)

    def test_export_retains_source_rows_and_manual_outcomes(self):
        statement = parse_rows(statement_rows())
        matched = payment(document_id=10, company="MAGNA PRAIA", amount=Decimal("100"))
        content = export_statement(statement, {24: BankReview("Conferido", "", matched.key)}, (matched,))
        sheet = load_workbook(BytesIO(content)).active
        self.assertEqual(sheet["A2"].value, 24)
        self.assertEqual(sheet["N2"].value, "Conferido")
        self.assertEqual(sheet["I2"].value, matched.launch_number)
        self.assertEqual(sheet["G5"].value, "=SUM(G2:G4)")
        self.assertEqual(sheet["G6"].value, 140)

    def test_manual_location_requires_reference_and_stays_distinct_from_exact_match(self):
        transaction = parse_rows(statement_rows()).transactions[0]
        with self.assertRaisesRegex(ValueError, "onde o lançamento"):
            classify_transaction(transaction, MANUAL_FOUND_STATUS, "", None, (), "MAGNA PRAIA", {})
        review = classify_transaction(transaction, MANUAL_FOUND_STATUS,
                                      "CMFlex, aguardando aprovação", None, (), "MAGNA PRAIA", {})
        self.assertEqual(review, BankReview(MANUAL_FOUND_STATUS, "CMFlex, aguardando aprovação"))
        statement = BankStatement("MAGNA PRAIA", date(2026, 10, 11), transaction.amount, (transaction,))
        sheet = load_workbook(BytesIO(export_statement(statement, {transaction.row_number: review}, (),
                                                       "MAGNA PRAIA"))).active
        self.assertEqual(sheet["N2"].value, MANUAL_FOUND_STATUS)
        self.assertEqual(sheet["O2"].value, "CMFlex, aguardando aprovação")
        self.assertEqual(sheet["P2"].value, "Manual")

    def test_export_separates_launched_and_unlaunched_items_for_the_company(self):
        statement = parse_rows(statement_rows())
        matched = payment(document_id=10, company="MAGNA PRAIA", amount=Decimal("100"))
        workbook = load_workbook(BytesIO(export_statement(statement, {}, (matched,), "MAGNA PRAIA")))
        self.assertEqual(workbook.sheetnames,
                         ["Conferência da fatura", "Lançados", "Sem aprovação", "Não lançados"])
        main_sheet = workbook["Conferência da fatura"]
        self.assertEqual(main_sheet["P1"].value, "Lançamento na busca")
        self.assertEqual([main_sheet.cell(row, 16).value for row in range(2, 5)], ["Sim", "Não", "Não"])
        self.assertEqual(workbook["Lançados"]["A2"].value, 24)
        self.assertEqual(workbook["Lançados"]["G3"].value, "=SUM(G2:G2)")
        self.assertEqual(workbook["Lançados"]["G4"].value, "='Sem aprovação'!G2")
        self.assertEqual(workbook["Lançados"]["G5"].value, "='Não lançados'!G4")
        self.assertEqual(workbook["Lançados"]["G6"].value, "=SUM(G3:G5)")
        self.assertEqual(workbook["Não lançados"].max_row, 4)
        without_company = load_workbook(BytesIO(export_statement(statement, {}, (matched,))))
        self.assertEqual(without_company.sheetnames, ["Conferência da fatura"])

    def test_export_matches_same_day_card_and_description_sums(self):
        def tx(row, day, amount, card="0684", description="DL *UberRides"):
            return BankTransaction(row, date(2026, 11, day), description, Decimal(amount),
                                   "TITULAR", card, "Nacional")

        transactions = (tx(43, 11, "5.00", description="DL*UberRides"),
                        tx(44, 11, "32.99", description="DL   *UberRides"),
                        tx(45, 11, "3.63"), tx(60, 15, "5.39"), tx(61, 15, "47.99"),
                        tx(62, 11, "5.00", card="9999"))
        statement = BankStatement("MAGNA PRAIA", date(2026, 12, 10), Decimal("100"), transactions)
        payments = (payment(document_id=10, company="MAGNA PRAIA", amount=Decimal("41.62"),
                            beneficiary="UBER DO BRASIL"),
                    payment(document_id=11, company="MAGNA PRAIA", amount=Decimal("53.38"),
                            beneficiary="UBER DO BRASIL"))
        groups = same_day_groups(transactions)
        self.assertEqual(groups[45], ((43, 44, 45), Decimal("41.62")))
        self.assertEqual(groups[61], ((60, 61), Decimal("53.38")))
        self.assertNotIn(62, groups)
        workbook = load_workbook(BytesIO(export_statement(statement, {}, payments, "MAGNA PRAIA")))
        launched = workbook["Lançados"]
        self.assertEqual([launched.cell(row, 1).value for row in range(2, 7)], [43, 44, 45, 60, 61])
        self.assertEqual(launched["Q4"].value, 41.62)
        self.assertEqual(launched["R4"].value, 1)
        self.assertIsNone(launched["T4"].value)
        self.assertEqual(launched["Q6"].value, 53.38)
        self.assertEqual(workbook["Não lançados"]["A2"].value, 62)

    def test_export_shows_candidate_and_approval_without_confirming_it(self):
        transaction = BankTransaction(24, date(2026, 11, 21), "PIAUI PLASTI-CT",
                                      Decimal("30"), "TITULAR", "0684", "Nacional")
        statement = BankStatement("CM SERVICOS", date(2026, 12, 11), transaction.amount, (transaction,))
        pending = payment(document_id=20, company="CM SERVICOS", amount=Decimal("30"),
                          beneficiary="PIAUI PLASTICOS", approval_status="Não Aprovado")
        workbook = load_workbook(BytesIO(export_statement(statement, {}, (pending,), "CM SERVICOS")))
        row = workbook.active
        self.assertEqual(row["I2"].value, pending.launch_number)
        self.assertEqual(row["J2"].value, "PIAUI PLASTICOS")
        self.assertEqual(row["N2"].value, "A conferir")
        self.assertEqual(row["P2"].value, "Sem aprovação")
        self.assertEqual(row["R2"].value, 1)
        self.assertEqual(row["S2"].value, "Não Aprovado")
        self.assertEqual(row["T2"].value, f"Lançamento {pending.launch_number} aguardando aprovação no CMFlex")
        self.assertEqual(workbook["Sem aprovação"]["A2"].value, 24)
        self.assertEqual(workbook["Não lançados"].max_row, 2)

    def test_export_flags_equal_value_with_unrelated_merchant(self):
        transaction = BankTransaction(24, date(2026, 11, 23), "STARLINK INTERNET",
                                      Decimal("249"), "TITULAR", "0684", "Nacional")
        statement = BankStatement("CM SERVICOS", date(2026, 12, 11), transaction.amount, (transaction,))
        candidate = payment(company="CM SERVICOS", amount=Decimal("249"),
                            beneficiary="ITAU UNIBANCO")
        sheet = load_workbook(BytesIO(export_statement(statement, {}, (candidate,), "CM SERVICOS"))).active
        self.assertEqual(sheet["P2"].value, "Sim")
        self.assertEqual(sheet["T2"].value, "Somente valor: verificar favorecido")

    def test_export_shows_attributed_candidate_and_flags_alternatives(self):
        transaction = BankTransaction(29, date(2026, 11, 19), "GOOGLE ADS",
                                      Decimal("3000"), "TITULAR", "0684", "Nacional")
        statement = BankStatement("CM SERVICOS", date(2026, 12, 11), transaction.amount, (transaction,))
        candidates = (
            payment(document_id=20, company="CM SERVICOS", launch_number="3000010",
                    beneficiary="GOOGLE INTERNET", amount=Decimal("3000")),
            payment(document_id=21, company="CM SERVICOS", launch_number="3000022",
                    beneficiary="GOOGLE INTERNET", amount=Decimal("3000")),
        )
        sheet = load_workbook(BytesIO(export_statement(statement, {}, candidates, "CM SERVICOS"))).active
        self.assertEqual(sheet["I2"].value, "3000010")
        self.assertEqual(sheet["P2"].value, "Sim")
        self.assertEqual(sheet["R2"].value, 2)
        self.assertEqual(sheet["T2"].value, "Vários candidatos: conferir documento")

        reviewed = {29: BankReview("Conferido", "", candidates[1].key)}
        sheet = load_workbook(BytesIO(export_statement(statement, reviewed, candidates, "CM SERVICOS"))).active
        self.assertEqual(sheet["I2"].value, "3000022")
        self.assertIsNone(sheet["T2"].value)

    def test_one_launch_never_covers_two_statement_rows(self):
        """Reported in fatura-conferida-20261211: T-PARK and ASSOCIACAO shared launch 500101."""
        def tx(row, day, description, amount):
            return BankTransaction(row, date(2026, 11, day), description, Decimal(amount),
                                   "TITULAR", "0684", "Nacional")

        transactions = (tx(50, 12, "T-PARK ESTACIONAMENTOS", "50"),
                        tx(58, 14, "ASSOCIACAO B-CT LEIRA", "50"),
                        tx(146, 23, "STARLINK INTERNET", "249"),
                        tx(148, 25, "DL *Starlink Brazil", "249"))
        statement = BankStatement("CM SERVICOS", date(2026, 12, 11), Decimal("598"), transactions)
        rows = (payment(document_id=1, company="CM SERVICOS", launch_number="500101",
                        beneficiary="ITAU UNIBANCO", amount=Decimal("50"), launch_date=date(2026, 12, 3)),
                payment(document_id=2, company="CM SERVICOS", launch_number="09102026",
                        beneficiary="ITAU UNIBANCO", amount=Decimal("249"), launch_date=date(2026, 10, 9)))
        allocations = allocate(transactions, rows, "CM SERVICOS")
        # Closest launch date wins: 03/12 is nearer to 14/11. The Starlink launch of 09/10
        # is from a past statement (more than 30 days before both purchases).
        self.assertEqual(sorted(allocations), [58])
        self.assertEqual(filter_transactions(transactions, rows, "CM SERVICOS", "Sem lançamento na busca"),
                         (transactions[0], transactions[2], transactions[3]))
        workbook = load_workbook(BytesIO(export_statement(statement, {}, rows, "CM SERVICOS")))
        sheet = workbook.active
        self.assertEqual([sheet.cell(line, 16).value for line in range(2, 6)], ["Não", "Sim", "Não", "Não"])
        self.assertIsNone(sheet["I2"].value)
        self.assertEqual(sheet["T2"].value, "Valor já atribuído a outra linha: conferir no CMFlex")
        self.assertEqual(sheet["T4"].value,
                         "Lançamento 09102026 de 09/10/2026 é anterior à compra: provável fatura anterior")

    def test_merchant_match_wins_over_equal_value_from_other_merchant(self):
        google = BankTransaction(72, date(2026, 11, 26), "DL *GOOGLE ADS55592891", Decimal("3000"),
                                 "TITULAR", "0684", "Nacional")
        infpay = BankTransaction(104, date(2026, 11, 26), "INFPAY INGRID ARAUJO RI", Decimal("3000"),
                                 "TITULAR", "1475", "Nacional")
        launch = payment(document_id=5, company="CM SERVICOS", launch_number="3000010",
                         beneficiary="GOOGLE INTERNET LTDA.", amount=Decimal("3000"))
        allocations = allocate((infpay, google), (launch,), "CM SERVICOS")
        self.assertEqual(allocations[72].payment, launch)
        self.assertNotIn(104, allocations)

    def test_same_day_group_is_consistent_and_partial_groups_stay_individual(self):
        def tx(row, amount, description="CANTINA PAST-CT UTTA"):
            return BankTransaction(row, date(2026, 11, 12), description, Decimal(amount),
                                   "TITULAR", "0684", "Nacional")

        cantina = (tx(51, "144.71"), tx(52, "144.68"))
        individual = payment(document_id=1, company="CM SERVICOS", amount=Decimal("144.71"),
                             beneficiary="ITAU UNIBANCO")
        allocations = allocate(cantina, (individual,), "CM SERVICOS")
        self.assertEqual(launch_state(51, allocations), "Sim")
        self.assertEqual(launch_state(52, allocations), "Não")
        summed = payment(document_id=2, company="CM SERVICOS", amount=Decimal("289.39"),
                         beneficiary="CANTINA PASTUTTA")
        allocations = allocate(cantina, (summed,), "CM SERVICOS")
        self.assertEqual({row: item.basis for row, item in allocations.items()},
                         {51: "Soma no mesmo dia", 52: "Soma no mesmo dia"})
        group = same_day_groups(cantina)[51]
        review = classify_transaction(cantina[0], "Conferido", "", summed.key, (summed,),
                                      "CM SERVICOS", {}, group)
        self.assertEqual(review.payment_key, summed.key)
        self.assertEqual(classify_transaction(cantina[1], "Conferido", "", summed.key, (summed,),
                                              "CM SERVICOS", {51: review}, group).payment_key, summed.key)

    def test_rejected_launch_is_not_launched_and_says_why(self):
        def tx(row, description, amount):
            return BankTransaction(row, date(2026, 11, 20), description, Decimal(amount),
                                   "TITULAR", "0684", "Nacional")

        transactions = (tx(1, "LATAM AIR*X", "500"), tx(2, "DOCA", "80"))
        statement = BankStatement("CM SERVICOS", date(2026, 12, 11), Decimal("580"), transactions)
        rows = (payment(document_id=1, company="CM SERVICOS", launch_number="111", amount=Decimal("500"),
                        beneficiary="TAM LINHAS AEREAS", approval_status="Reprovado"),
                payment(document_id=2, company="CM SERVICOS", launch_number="222", amount=Decimal("80"),
                        beneficiary="DOCA", approval_status="Sem BPM"))
        self.assertEqual(filter_transactions(transactions, rows, "CM SERVICOS", "Sem lançamento na busca"),
                         (transactions[0],))
        self.assertEqual(filter_transactions(transactions, rows, "CM SERVICOS", "Sem aprovação na busca"),
                         (transactions[1],))
        sheet = load_workbook(BytesIO(export_statement(statement, {}, rows, "CM SERVICOS"))).active
        self.assertEqual(sheet["P2"].value, "Não")
        self.assertIsNone(sheet["I2"].value)
        self.assertEqual(sheet["S2"].value, "Reprovado")
        self.assertEqual(sheet["T2"].value, "Lançamento 111 reprovado no CMFlex")
        self.assertEqual(sheet["P3"].value, "Sem aprovação")
        self.assertEqual(sheet["T3"].value, "Lançamento 222 sem fluxo de aprovação no CMFlex")

    def test_installment_matches_launch_for_the_full_price(self):
        parcel = BankTransaction(114, date(2026, 8, 14), "LATAM C           04/04", Decimal("406.95"),
                                 "TITULAR", "6590", "Nacional")
        total = payment(document_id=1, company="CM SERVICOS", launch_number="1627", amount=Decimal("1627.80"),
                        beneficiary="TAM LINHAS AEREAS", launch_date=date(2026, 9, 11))
        allocations = allocate((parcel,), (total,), "CM SERVICOS")
        self.assertEqual(allocations[114].basis, "Parcelado pelo total")
        self.assertEqual(classify_transaction(parcel, "Conferido", "", total.key, (total,),
                                              "CM SERVICOS", {}).payment_key, total.key)
        statement = BankStatement("CM SERVICOS", date(2026, 12, 11), parcel.amount, (parcel,))
        sheet = load_workbook(BytesIO(export_statement(statement, {}, (total,), "CM SERVICOS"))).active
        self.assertEqual(sheet["P2"].value, "Sim")
        self.assertEqual(sheet["T2"].value, "Parcela: lançamento 1627 pelo total da compra")

    def test_launch_with_other_payment_method_counts_and_asks_for_correction(self):
        def tx(row, description, amount):
            return BankTransaction(row, date(2026, 11, 19), description, Decimal(amount),
                                   "TITULAR", "0684", "Nacional")

        doca, decolar, other = tx(66, "DOCA        -CT", "187.09"), tx(36, "DECOLAR", "274.12"), tx(5, "PADARIA", "600")
        rows = (payment(document_id=1, company="CM SERVICOS", launch_number="18709", amount=Decimal("187.09"),
                        beneficiary="FORNECEDOR QUALQUER", payment_method=""),
                payment(document_id=2, company="CM SERVICOS", launch_number="2741201", amount=Decimal("274.12"),
                        beneficiary="DECOLAR. COM LTDA.", payment_method="Boletos de Outros Bancos"),
                # A supplier bill of the same value and another beneficiary is not a card purchase.
                payment(document_id=3, company="CM SERVICOS", launch_number="9", amount=Decimal("600"),
                        beneficiary="ENERGIA SA", payment_method="Boletos de Outros Bancos"))
        statement = BankStatement("CM SERVICOS", date(2026, 12, 11), Decimal("1061.21"), (doca, decolar, other))
        sheet = load_workbook(BytesIO(export_statement(statement, {}, rows, "CM SERVICOS"))).active
        self.assertEqual([sheet.cell(line, 16).value for line in (2, 3, 4)], ["Sim", "Sim", "Não"])
        self.assertEqual(sheet["T2"].value, "Lançamento 18709 com forma de pagamento em branco "
                                            "no CMFlex: corrigir para cartão")
        self.assertEqual(sheet["T3"].value, "Lançamento 2741201 com forma de pagamento Boletos de "
                                            "Outros Bancos no CMFlex: corrigir para cartão")
        confirmed = {66: BankReview("Conferido", "", rows[0].key)}
        sheet = load_workbook(BytesIO(export_statement(statement, confirmed, rows, "CM SERVICOS"))).active
        self.assertIn("corrigir para cartão", sheet["T2"].value)

    def test_launch_tabs_partition_the_statement(self):
        def tx(row, amount, description):
            return BankTransaction(row, date(2026, 11, 20), description, Decimal(amount),
                                   "TITULAR", "0684", "Nacional")

        transactions = (tx(1, "10", "FACEBK *A"), tx(2, "30", "PIAUI PLASTI-CT"), tx(3, "7", "DOCA"))
        rows = (payment(document_id=1, company="CM SERVICOS", amount=Decimal("10"),
                        beneficiary="FACEBOOK SERVICOS"),
                payment(document_id=2, company="CM SERVICOS", amount=Decimal("30"),
                        beneficiary="PIAUI PLASTICOS", approval_status="Não Aprovado"))
        tabs = [filter_transactions(transactions, rows, "CM SERVICOS", name) for name in
                ("Com lançamento na busca", "Sem aprovação na busca", "Sem lançamento na busca")]
        self.assertEqual([[item.row_number for item in tab] for tab in tabs], [[1], [2], [3]])

    def test_upload_is_consumed_and_not_kept_on_disk(self):
        statement = parse_rows(statement_rows())
        page = MagicMock(web=True, width=760)
        page.overlay = []
        page.get_upload_url.return_value = "/upload?signature=test"
        on_loaded = MagicMock()
        with TemporaryDirectory() as folder, patch("automations.cartoes_credito.bank_panel.parse_statement", return_value=statement):
            view = build_bank_panel(page, colors=lambda: DARK,
                                    payments=lambda: (payment(company="MAGNA PRAIA", amount=Decimal("99")),),
                                    company=lambda: "MAGNA PRAIA",
                                    lookup_state=lambda: "", on_loaded=on_loaded,
                                    download_file=MagicMock(), upload_dir=folder,
                                    store=CardStore(Path(folder) / "cartoes.sqlite3"))
            picker = page.overlay[0]
            picker.upload = MagicMock()
            picked = MagicMock(files=[MagicMock(name="fatura.xlsx", size=1234)])
            picker.on_result(picked)
            token = page.get_upload_url.call_args.args[0]
            path = Path(folder) / token
            path.write_bytes(b"temporary workbook")
            picker.on_upload(MagicMock(error=None, progress=1.0))
            self.assertIs(view.statement(), statement)
            self.assertFalse(path.exists())
            on_loaded.assert_called_once_with(statement)
            rows = view.control.content.controls[-1]
            self.assertIsInstance(rows, ft.Column)
            self.assertIsNone(rows.scroll)
            self.assertEqual(view.control.content.horizontal_alignment, ft.CrossAxisAlignment.STRETCH)
            self.assertEqual(len(rows.controls), len(statement.transactions) + 1)
            def tab(value):
                return next(item for item in walk(view.control)
                            if isinstance(item, ft.TextButton) and item.data == value)

            self.assertEqual(tab("Sem lançamento na busca").text, f"Não lançados ({len(statement.transactions)})")
            tab("Sem lançamento na busca").on_click(None)
            self.assertEqual(len(view.control.content.controls[-1].controls), len(statement.transactions) + 1)
            self.assertEqual(tab("Com lançamento na busca").text, "Lançados (0)")
            tab("Com lançamento na busca").on_click(None)
            self.assertEqual(len(view.control.content.controls[-1].controls), 1)
            tab("Todos").on_click(None)
            self.assertFalse(rows.controls[1].content.wrap)
            action = next(item for item in walk(rows.controls[1]) if isinstance(item, ft.OutlinedButton))
            action.on_click(None)
            dialog = page.open.call_args.args[0]
            self.assertEqual(dialog.content.width, 712)
            self.assertEqual(dialog.content.height, 370)
            self.assertTrue(any(isinstance(item, ft.Text) and
                                "A busca não encontrou" in item.value
                                for item in walk(dialog)))
            self.assertFalse(any(isinstance(item, ft.RadioGroup) for item in dialog.content.content.controls))
            result = next(item for item in walk(dialog) if isinstance(item, ft.Dropdown)
                          and item.label == "Resultado")
            self.assertEqual([option.key for option in result.options],
                             ["A conferir", "Pendente", MANUAL_FOUND_STATUS])
            result.value = "Pendente"
            result.on_change(None)
            reason = next(item for item in walk(dialog) if isinstance(item, ft.TextField)
                          and item.label == "Pendência ou localização no CMFlex")
            reason.value = "Estorno sem lançamento correspondente"
            dialog.actions[-1].on_click(None)
            export = next(item for item in walk(view.control) if isinstance(item, ft.OutlinedButton)
                          and item.text == "Baixar parcial")
            self.assertFalse(export.disabled)
            self.assertTrue(dialog._build_add_commands())
            self.assertTrue(view.control._build_add_commands())

    def test_card_charge_has_a_clear_review_path_in_the_dialog(self):
        fee = BankTransaction(24, date(2026, 8, 30), "ANUIDADE DIFERENCI09/12",
                              Decimal("20.50"), "TITULAR", "1528", "Nacional")
        statement = BankStatement("MAGNA PRAIA", date(2026, 10, 11), fee.amount, (fee,))
        page = MagicMock(web=True, width=1200)
        page.overlay = []
        page.get_upload_url.return_value = "/upload?signature=test"
        with TemporaryDirectory() as folder, patch("automations.cartoes_credito.bank_panel.parse_statement",
                                                   return_value=statement):
            view = build_bank_panel(page, colors=lambda: DARK, payments=lambda: (),
                                    company=lambda: "MAGNA PRAIA", lookup_state=lambda: "",
                                    on_loaded=lambda _: None, download_file=MagicMock(), upload_dir=folder,
                                    store=CardStore(Path(folder) / "cartoes.sqlite3"))
            picker = page.overlay[0]
            picker.upload = MagicMock()
            picker.on_result(MagicMock(files=[MagicMock(name="fatura.xlsx", size=1234)]))
            path = Path(folder) / page.get_upload_url.call_args.args[0]
            path.write_bytes(b"temporary workbook")
            picker.on_upload(MagicMock(error=None, progress=1.0))

            action = next(item for item in walk(view.control) if isinstance(item, ft.OutlinedButton)
                          and item.text == "Conferir")
            action.on_click(None)
            dialog = page.open.call_args.args[0]
            self.assertEqual(dialog.title.value, "Conferir item da fatura")
            self.assertEqual(dialog.content.height, 430)
            self.assertTrue(any(isinstance(item, ft.Text) and item.value == "Encargo do cartão"
                                for item in walk(dialog)))
            self.assertTrue(any(isinstance(item, ft.Text) and
                                "Não encontramos lançamento interno de R$ 20,50" in item.value
                                for item in walk(dialog)))
            result = next(item for item in walk(dialog) if isinstance(item, ft.Dropdown)
                          and item.label == "Resultado")
            self.assertEqual([option.key for option in result.options],
                             ["A conferir", "Pendente", MANUAL_FOUND_STATUS, CARD_CHARGE_STATUS])
            self.assertTrue(dialog._build_add_commands())
            result.value = CARD_CHARGE_STATUS
            result.on_change(None)
            dialog.actions[-1].on_click(None)
            self.assertTrue(any(isinstance(item, ft.Text) and item.value == CARD_CHARGE_STATUS
                                for item in walk(view.control)))
            self.assertTrue(any(isinstance(item, ft.Text) and "1 de 1 itens analisados" in item.value
                                for item in walk(view.control)))
