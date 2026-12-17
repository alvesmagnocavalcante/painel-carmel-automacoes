"""Sugestões por valor e conferência humana das transações da fatura."""

from dataclasses import dataclass
from datetime import date
from decimal import Decimal
import re
import unicodedata

from automations.cartoes_credito.data import CardPayment, STATUSES
from automations.cartoes_credito.statement import BankTransaction


PaymentKey = tuple[int, int]
CARD_CHARGE_STATUS = "Encargo conferido"
MANUAL_FOUND_STATUS = "Localizado no CMFlex"
APPROVED, REJECTED, NO_WORKFLOW = "Aprovado", "Reprovado", "Sem BPM"


def approval_note(payment: CardPayment) -> str:
    """Plain-language reason a CMFlex launch does not count as approved."""
    if payment.approval_status == REJECTED:
        return f"Lançamento {payment.launch_number} reprovado no CMFlex"
    if payment.approval_status == NO_WORKFLOW:
        return f"Lançamento {payment.launch_number} sem fluxo de aprovação no CMFlex"
    return f"Lançamento {payment.launch_number} aguardando aprovação no CMFlex"
TRANSACTION_FILTERS = ("Todos", "Com lançamento na busca", "Sem aprovação na busca",
                       "Sem lançamento na busca", "Encargos")


@dataclass(frozen=True)
class BankReview:
    status: str = "A conferir"
    reason: str = ""
    payment_key: PaymentKey | None = None


def is_card_charge(transaction: BankTransaction) -> bool:
    return transaction.category == "Encargo" or bool(
        re.match(r"^(anuidade|iof)\b", transaction.description.strip(), re.IGNORECASE)
    )


def suggest_matches(transaction: BankTransaction, payments: tuple[CardPayment, ...],
                    company: str) -> tuple[CardPayment, ...]:
    if company == "Todos":
        return ()

    def distance(launch_date: date | None) -> int:
        return abs((launch_date - transaction.purchase_date).days) if launch_date else 9999

    return tuple(sorted((payment for payment in payments
                         if payment.company == company and payment.approval_status == APPROVED
                         and payment.amount == transaction.amount),
                        key=lambda payment: (distance(payment.launch_date), payment.launch_number)))


def same_day_groups(transactions: tuple[BankTransaction, ...]) -> dict[int, tuple[tuple[int, ...], Decimal]]:
    """Group identical descriptions on the same card and purchase date."""
    groups: dict[tuple[date, str, str, str, str], list[BankTransaction]] = {}
    for item in transactions:
        description = re.sub(r"\s+", "", item.description.casefold())
        key = (item.purchase_date, item.card_last_four, item.cardholder, item.category, description)
        groups.setdefault(key, []).append(item)
    result = {}
    for members in groups.values():
        if len(members) < 2:
            continue
        rows = tuple(item.row_number for item in members)
        total = sum((item.amount for item in members), Decimal("0"))
        for row_number in rows:
            result[row_number] = (rows, total)
    return result


LAUNCH_YES, LAUNCH_MANUAL, LAUNCH_UNAPPROVED, LAUNCH_NONE = "Sim", "Manual", "Sem aprovação", "Não"
LINKED_BASIS = "Vínculo da conferência"
GROUP_BASIS = "Soma no mesmo dia"
INSTALLMENT_BASIS = "Parcelado pelo total"
# A card purchase is never launched in CMFlex long before it happens: such a launch
# belongs to an earlier statement (e.g. last month's Starlink of the same value).
MAX_DAYS_BEFORE_PURCHASE = 30
CARD_METHOD = "Cartão de Crédito"


def installment(transaction: BankTransaction) -> tuple[int, int] | None:
    """``LATAM C 04/04`` -> (4, 4): parcel number and number of parcels."""
    match = re.search(r"(\d{2})/(\d{2})\s*$", transaction.description)
    if not match:
        return None
    number, total = int(match.group(1)), int(match.group(2))
    return (number, total) if 1 <= number <= total and total > 1 else None


def amount_options(transaction: BankTransaction,
                   groups: dict[int, tuple[tuple[int, ...], Decimal]]) -> dict[Decimal, str]:
    """Values a single CMFlex launch may carry for this row."""
    options = {transaction.amount: "Individual"}
    parcels = installment(transaction)
    if parcels and transaction.amount > 0:
        options.setdefault(transaction.amount * parcels[1], INSTALLMENT_BASIS)
    group = groups.get(transaction.row_number)
    if group:
        options.setdefault(group[1], GROUP_BASIS)
    return options


def _normalize_merchant(value: str) -> str:
    text = "".join(char for char in unicodedata.normalize("NFKD", value.casefold())
                   if not unicodedata.combining(char))
    return re.sub(r"[^a-z0-9]", "", text.replace("facebk", "facebook"))


def merchant_matches(transaction: BankTransaction, payment: CardPayment) -> bool:
    description = _normalize_merchant(transaction.description)
    words = re.findall(r"[a-z0-9]{4,}", payment.beneficiary.casefold())
    return any(_normalize_merchant(word) in description for word in words)


def is_card_method(payment: CardPayment) -> bool:
    return payment.payment_method == CARD_METHOD


def launched_too_early(transaction: BankTransaction, payment: CardPayment) -> bool:
    return bool(payment.launch_date and
                (transaction.purchase_date - payment.launch_date).days > MAX_DAYS_BEFORE_PURCHASE)


def eligible(transaction: BankTransaction, payment: CardPayment) -> bool:
    """A launch may explain this row.

    Launches with another payment method (boleto, transferência...) only count when
    the method is blank or the beneficiary matches: otherwise any supplier bill of
    the same value would look like a card purchase.
    """
    if launched_too_early(transaction, payment):
        return False
    return (is_card_method(payment) or not payment.payment_method.strip()
            or merchant_matches(transaction, payment))


def candidate_payments(transaction: BankTransaction, payments: tuple[CardPayment, ...], company: str,
                       groups: dict[int, tuple[tuple[int, ...], Decimal]]) -> tuple[tuple[CardPayment, str, bool], ...]:
    """Rank amount candidates without treating them as confirmed links."""
    if company == "Todos":
        return ()
    amounts = amount_options(transaction, groups)

    def distance(payment: CardPayment) -> int:
        return abs((payment.launch_date - transaction.purchase_date).days) if payment.launch_date else 9999

    candidates = ((payment, amounts[payment.amount], merchant_matches(transaction, payment))
                  for payment in payments if payment.company == company and payment.amount in amounts
                  and eligible(transaction, payment))
    return tuple(sorted(candidates, key=lambda item: (
        item[0].approval_status != APPROVED, not item[2], not is_card_method(item[0]),
        distance(item[0]), item[0].launch_number,
    )))


def earlier_launches(transaction: BankTransaction, payments: tuple[CardPayment, ...],
                     company: str) -> tuple[CardPayment, ...]:
    """Same-value launches dated well before the purchase (likely a past statement)."""
    return tuple(payment for payment in payments
                 if payment.company == company and payment.amount == transaction.amount
                 and launched_too_early(transaction, payment))


@dataclass(frozen=True)
class Allocation:
    """The single CMFlex launch attributed to a statement row (or none)."""
    payment: CardPayment | None
    basis: str
    merchant: bool = False

    @property
    def state(self) -> str:
        if self.basis == MANUAL_FOUND_STATUS:
            return LAUNCH_MANUAL
        if self.payment is None:
            return LAUNCH_NONE
        return LAUNCH_YES if self.payment.approval_status == APPROVED else LAUNCH_UNAPPROVED


def allocate(transactions: tuple[BankTransaction, ...], payments: tuple[CardPayment, ...],
             company: str, reviews: dict[int, BankReview] | None = None) -> dict[int, Allocation]:
    """Attribute each CMFlex launch to at most one statement row or same-day group.

    Links saved in the review come first. Then the best remaining pairs win:
    same merchant, card payment method, approved, individual amount, closest date.
    A launch already used can never make a second row look launched.
    """
    if company == "Todos":
        return {}
    # A rejected launch was refused in CMFlex: it never makes a row look launched.
    pool = {payment.key: payment for payment in payments
            if payment.company == company and payment.amount is not None
            and payment.approval_status != REJECTED}
    result: dict[int, Allocation] = {}
    used: set[PaymentKey] = set()
    by_row = {item.row_number: item for item in transactions}
    for row_number, review in (reviews or {}).items():
        if row_number not in by_row:
            continue
        if review.status == MANUAL_FOUND_STATUS:
            result[row_number] = Allocation(None, MANUAL_FOUND_STATUS)
        elif review.payment_key in pool:
            linked = pool[review.payment_key]
            result[row_number] = Allocation(linked, LINKED_BASIS,
                                            merchant_matches(by_row[row_number], linked))
            used.add(linked.key)

    groups = same_day_groups(transactions)
    units = []
    for item in transactions:
        for amount, basis in amount_options(item, {}).items():
            units.append(((item,), amount, basis))
    seen_groups = set()
    for rows, total in groups.values():
        if rows not in seen_groups:
            seen_groups.add(rows)
            units.append((tuple(by_row[row] for row in rows), total, GROUP_BASIS))
    rank = {"Individual": 0, INSTALLMENT_BASIS: 1, GROUP_BASIS: 2}
    pairs = []
    for members, amount, basis in units:
        if any(item.row_number in result for item in members):
            continue
        first = members[0]
        for payment in pool.values():
            if payment.key in used or payment.amount != amount or not eligible(first, payment):
                continue
            distance = (abs((payment.launch_date - first.purchase_date).days)
                        if payment.launch_date else 9999)
            merchant = merchant_matches(first, payment)
            pairs.append(((not merchant, not is_card_method(payment), payment.approval_status != APPROVED,
                           rank[basis], distance, payment.launch_number, first.row_number),
                          members, payment, merchant, basis))
    for _, members, payment, merchant, basis in sorted(pairs, key=lambda pair: pair[0]):
        if payment.key in used or any(item.row_number in result for item in members):
            continue
        used.add(payment.key)
        for item in members:
            result[item.row_number] = Allocation(payment, basis, merchant)
    return result


def attention(transaction: BankTransaction, allocation: Allocation | None,
              candidates: tuple[tuple[CardPayment, str, bool], ...],
              earlier: tuple[CardPayment, ...], used: set[PaymentKey]) -> tuple[str, str] | None:
    """One plain sentence on what to check for this row, and its level.

    Levels: ``danger`` (refused), ``warning`` (needs action), ``info`` (just verify).
    Shared by the screen and the spreadsheet so both always say the same thing.
    """
    payment = allocation.payment if allocation else None
    if allocation and allocation.basis == MANUAL_FOUND_STATUS:
        return None
    if payment is None:
        rejected = [item for item, _, _ in candidates if item.approval_status == REJECTED]
        if rejected:
            return approval_note(rejected[0]), "danger"
        if any(item.key in used for item, _, _ in candidates):
            return "Valor já atribuído a outra linha: conferir no CMFlex", "warning"
        if earlier:
            launch = earlier[0]
            return (f"Lançamento {launch.launch_number} de {launch.launch_date:%d/%m/%Y} é anterior "
                    "à compra: provável fatura anterior", "info")
        return None
    if payment.approval_status != APPROVED:
        return approval_note(payment), "danger" if payment.approval_status == REJECTED else "warning"
    if not is_card_method(payment):
        method = payment.payment_method.strip() or "em branco"
        return (f"Lançamento {payment.launch_number} com forma de pagamento {method} "
                "no CMFlex: corrigir para cartão", "warning")
    if allocation.basis == INSTALLMENT_BASIS:
        return f"Parcela: lançamento {payment.launch_number} pelo total da compra", "info"
    if not allocation.merchant:
        return "Somente valor: verificar favorecido", "info"
    if allocation.basis != LINKED_BASIS and any(
            item.key not in used and item.amount == payment.amount
            and item.approval_status != REJECTED for item, _, _ in candidates):
        return "Vários candidatos: conferir documento", "info"
    return None


def launch_state(row_number: int, allocations: dict[int, Allocation]) -> str:
    allocation = allocations.get(row_number)
    return allocation.state if allocation else LAUNCH_NONE


def matched_rows(transactions: tuple[BankTransaction, ...], payments: tuple[CardPayment, ...],
                 company: str, reviews: dict[int, BankReview] | None = None) -> set[int]:
    allocations = allocate(transactions, payments, company, reviews)
    return {row for row in allocations if launch_state(row, allocations) in (LAUNCH_YES, LAUNCH_MANUAL)}


def filter_transactions(transactions: tuple[BankTransaction, ...], payments: tuple[CardPayment, ...],
                        company: str, selected_filter: str,
                        reviews: dict[int, BankReview] | None = None) -> tuple[BankTransaction, ...]:
    if selected_filter == "Todos":
        return transactions
    if selected_filter == "Encargos":
        return tuple(item for item in transactions if is_card_charge(item))
    if selected_filter not in TRANSACTION_FILTERS or company == "Todos":
        return ()
    # The three search filters partition the statement: every row is in exactly one.
    allocations = allocate(transactions, payments, company, reviews)
    wanted = {"Com lançamento na busca": (LAUNCH_YES, LAUNCH_MANUAL),
              "Sem aprovação na busca": (LAUNCH_UNAPPROVED,),
              "Sem lançamento na busca": (LAUNCH_NONE,)}[selected_filter]
    return tuple(item for item in transactions
                 if launch_state(item.row_number, allocations) in wanted)


def classify_transaction(transaction: BankTransaction, status: str, reason: str,
                         payment_key: PaymentKey | None, payments: tuple[CardPayment, ...],
                         company: str, existing: dict[int, BankReview],
                         group: tuple[tuple[int, ...], Decimal] | None = None) -> BankReview:
    """Validate a review; ``group`` lets one launch cover a same-day group of rows."""
    if status not in (*STATUSES, CARD_CHARGE_STATUS, MANUAL_FOUND_STATUS):
        raise ValueError("Classificação inválida.")
    reason = reason.strip()
    if status == "Pendente" and not reason:
        raise ValueError("Informe o motivo da pendência.")
    if status == MANUAL_FOUND_STATUS and not reason:
        raise ValueError("Informe onde o lançamento foi localizado no CMFlex.")
    selected = next((payment for payment in payments if payment.key == payment_key), None)
    if payment_key is not None and (selected is None or selected.company != company):
        raise ValueError("Selecione um lançamento válido da empresa consultada.")
    if status == CARD_CHARGE_STATUS:
        if not is_card_charge(transaction):
            raise ValueError("Apenas anuidades, IOF e encargos do cartão podem ser conferidos sem lançamento interno.")
        if payment_key is not None:
            raise ValueError("Desmarque o lançamento interno para conferir este encargo pela fatura.")
    if status == MANUAL_FOUND_STATUS and payment_key is not None:
        raise ValueError("Desmarque o lançamento da busca para registrar a localização manual.")
    group_rows = group[0] if group else (transaction.row_number,)
    if payment_key is not None and any(
            row_number not in group_rows and review.payment_key == payment_key
            for row_number, review in existing.items()):
        raise ValueError("Este lançamento do CMFlex já está vinculado a outra linha da fatura.")
    if status == "Conferido":
        if selected is None:
            raise ValueError("Associe um lançamento do CMFlex antes de marcar Conferido.")
        if selected.approval_status != APPROVED:
            raise ValueError("O lançamento do CMFlex ainda não está aprovado.")
        allowed = amount_options(transaction, {transaction.row_number: group} if group else {})
        if selected.amount is None or selected.amount not in allowed:
            raise ValueError("O valor do CMFlex diverge da fatura. Registre como Pendente.")
    return BankReview(status, reason if status in ("Pendente", MANUAL_FOUND_STATUS) else "", payment_key)
