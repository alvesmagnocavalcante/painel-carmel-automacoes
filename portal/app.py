"""Web portal navigation; payment conference rules remain in the Bordero module."""

import asyncio

import flet as ft

from automations.bordero.panel import main as build_bordero
from automations.inventario.panel import main as build_inventory
from automations.inventario.financial_panel import main as build_financial_inventory
from automations.inventario.action_panel import main as build_action_plan
from automations.cartoes_credito.panel import main as build_cards
from automations.cartao_flash.panel import main as build_flash
from automations.dda.panel import main as build_dda
from portal.components import module_card, nav_item
from portal.theme import FONT_DISPLAY, GAP, PAGE_PADDING, RADIUS_LG, get_palette


def main(page, web_download, attachment_download=None, card_upload_dir=None):
    dark = True
    collapsed = False
    body = ft.Container(expand=True)
    sidebar = ft.Container(width=224, padding=18, animate=ft.Animation(200, ft.AnimationCurve.EASE_IN_OUT))
    # Decorative Carmel symbol in the free space of the menu: it breathes (fades, grows) and floats.
    # The transition lasts the whole interval with a sine curve, so the motion is continuous and soft.
    BREATH_SECONDS = 3.5
    EMBLEM_FRAMES = ((0.35, 0.95, ft.Offset(0, 0.03)), (0.85, 1.03, ft.Offset(0, -0.03)))
    EMBLEM_SIZES = {False: (124, 104), True: (40, 40)}  # expanded / collapsed menu
    breath = ft.Animation(int(BREATH_SECONDS * 1000), ft.AnimationCurve.EASE_IN_OUT_SINE)
    emblem_frame = 0

    def make_emblem() -> ft.Image:
        # Rebuilt with the menu: Flet detaches a control reused in a new menu, and its updates
        # would then never reach the browser.
        opacity, scale, offset = EMBLEM_FRAMES[emblem_frame]
        width, height = EMBLEM_SIZES[collapsed]
        return ft.Image(src="/carmel-symbol-white.png" if dark else "/carmel-symbol-brown.png",
                        width=width, height=height, fit=ft.ImageFit.CONTAIN,
                        opacity=opacity, scale=scale, offset=offset, visible=emblem_fits(),
                        semantics_label="Símbolo Carmel",
                        animate_opacity=breath, animate_scale=breath, animate_offset=breath)

    def emblem_fits():
        # Collapsed, the emblem is the menu's only brand mark, so it always shows.
        return collapsed or not isinstance(page.height, (int, float)) or page.height >= 620

    emblem = None

    def palette():
        return get_palette(dark)

    def home():
        colors = palette()

        def card(name, title, description, icon, route, button, semantic):
            return module_card(name, title, description, icon, route, button, semantic, colors, page.go)

        return ft.Container(padding=PAGE_PADDING, content=ft.Column([
            ft.Container(ft.ResponsiveRow([
                ft.Container(ft.Column([
                    ft.Text("FINANCEIRO • CARMEL HOTÉIS", size=10, weight=ft.FontWeight.W_600,
                            color=colors["accent"]),
                    ft.Text("Central de automações financeiras", size=32, font_family=FONT_DISPLAY,
                            weight=ft.FontWeight.W_600, color=colors["text"]),
                    ft.Text("Conferência, acompanhamento e controle em um só lugar.",
                            size=13, color=colors["muted"]),
                ], spacing=4, tight=True), col=12),
            ], vertical_alignment=ft.CrossAxisAlignment.CENTER),
                padding=ft.padding.symmetric(horizontal=24, vertical=18), border_radius=RADIUS_LG,
                bgcolor=colors["hero"], border=ft.border.all(1, colors["border"])),
            ft.Container(height=8),
            ft.Row([
                ft.Text("Automações disponíveis", size=15, weight=ft.FontWeight.W_600, color=colors["text"]),
                ft.Text("Selecione a automação para começar.", size=12, color=colors["muted"]),
            ], spacing=10, wrap=True, vertical_alignment=ft.CrossAxisAlignment.END),
            ft.ResponsiveRow([
                card("Borderô", "Conferência de pagamentos em aberto",
                     "Consulte o período, confira os anexos e classifique os pagamentos.",
                     ft.Icons.FACT_CHECK_OUTLINED, "/bordero", "Abrir conferência", "info"),
                card("Inventário", "Conferência mensal dos almoxarifados",
                     "Contagens, impacto financeiro e plano de ação dos almoxarifados.",
                     ft.Icons.INVENTORY_2_OUTLINED, "/inventario", "Consultar inventário", "money"),
                card("Cartões de crédito", "Conferência de faturas e anexos",
                     "Importe a fatura XLSX, confira os PDFs e registre pendências.",
                     ft.Icons.CREDIT_CARD_OUTLINED, "/cartoes", "Conferir cartões", "warning"),
                card("Cartão Flash", "Conciliação de despesas corporativas",
                     "Importe o extrato Flash, identifique pendências no CMFlex e gere cobranças.",
                     ft.Icons.BOLT_OUTLINED, "/flash", "Conferir Flash", "money"),
                card("DDA", "Conferência da planilha do DDA",
                     "Importe o DDA do Itaú, concilie com o CMFlex e gere cobranças de boletos.",
                     ft.Icons.RECEIPT_LONG_OUTLINED, "/dda", "Conferir DDA", "info"),
            ], spacing=GAP, run_spacing=GAP),
        ], spacing=GAP, scroll=ft.ScrollMode.AUTO))

    def navigation():
        nonlocal emblem
        colors = palette()

        def item(label, icon, route):
            return nav_item(label, icon, route, page.route, collapsed, colors, page.go)

        sidebar.bgcolor = colors["surface"]
        sidebar.width = 76 if collapsed else 224
        sidebar.padding = ft.padding.symmetric(horizontal=10 if collapsed else 14, vertical=14)
        sidebar.border = ft.border.only(right=ft.BorderSide(1, colors["border"]))
        emblem = make_emblem()
        if collapsed:
            brand = emblem  # one symbol only: the breathing emblem takes the logo's place
        else:
            # Tint the original transparent logo instead of recreating its lettering.
            brand = ft.Image(src="/carmel-logo.png", width=172, height=64,
                             color="#FFFFFF" if dark else None,
                             color_blend_mode=ft.BlendMode.SRC_IN if dark else None,
                             fit=ft.ImageFit.CONTAIN, semantics_label="Carmel Hotéis")
        theme_icon = ft.Icons.LIGHT_MODE_OUTLINED if dark else ft.Icons.DARK_MODE_OUTLINED
        theme_label = "Modo claro" if dark else "Modo escuro"
        toggle = ft.IconButton(
            ft.Icons.KEYBOARD_DOUBLE_ARROW_RIGHT if collapsed else ft.Icons.KEYBOARD_DOUBLE_ARROW_LEFT,
            tooltip="Expandir menu" if collapsed else "Recolher menu",
            icon_color=colors["muted"], icon_size=18, on_click=toggle_sidebar,
        )
        if collapsed:
            footer = ft.Column([
                ft.IconButton(theme_icon, tooltip=theme_label, icon_size=18,
                              icon_color=colors["warning"] if dark else colors["info"],
                              on_click=bordero.toggle_theme),
                toggle,
            ], spacing=2, horizontal_alignment=ft.CrossAxisAlignment.CENTER)
        else:
            footer = ft.Row([
                ft.TextButton(theme_label, icon=theme_icon,
                              icon_color=colors["warning"] if dark else colors["info"],
                              style=ft.ButtonStyle(color=colors["muted"]),
                              on_click=bordero.toggle_theme),
                toggle,
            ], alignment=ft.MainAxisAlignment.SPACE_BETWEEN)
        sidebar.content = ft.Column([
            ft.Container(brand, height=64, alignment=ft.alignment.center,
                         tooltip="Carmel Hotéis • Início", on_click=lambda _: page.go("/")),
            ft.Divider(height=12, color=colors["border"]),
            ft.Container(ft.Text("AUTOMAÇÕES", size=10, color=colors["muted"], weight=ft.FontWeight.W_600),
                         padding=ft.padding.only(left=12, bottom=2), visible=not collapsed),
            item("Início", ft.Icons.HOME_OUTLINED, "/"),
            item("Borderô", ft.Icons.FACT_CHECK_OUTLINED, "/bordero"),
            item("Inventário", ft.Icons.INVENTORY_2_OUTLINED, "/inventario"),
            item("Cartões de crédito", ft.Icons.CREDIT_CARD_OUTLINED, "/cartoes"),
            item("Cartão Flash", ft.Icons.BOLT_OUTLINED, "/flash"),
            item("DDA", ft.Icons.RECEIPT_LONG_OUTLINED, "/dda"),
            ft.Container(None if collapsed else emblem, expand=True, alignment=ft.alignment.center,
                         clip_behavior=ft.ClipBehavior.HARD_EDGE),
            ft.Divider(height=12, color=colors["border"]),
            footer,
        ], expand=True, spacing=4)

    def toggle_sidebar(_):
        nonlocal collapsed
        collapsed = not collapsed
        navigation()
        inventory.resize()
        financial_inventory.resize()
        action_plan.resize()
        flash_panel.resize()
        dda_panel.resize()
        page.update()

    def theme_changed(is_dark):
        nonlocal dark
        dark = is_dark
        inventory.apply_theme(is_dark)
        financial_inventory.apply_theme(is_dark)
        action_plan.apply_theme(is_dark)
        cards.apply_theme(is_dark)
        flash_panel.apply_theme(is_dark)
        dda_panel.apply_theme(is_dark)
        navigation()
        if page.route == "/":
            body.content = home()

    # Build once per browser session, without querying the database.
    # Reusing the controls preserves classifications when navigating to the home screen.
    bordero = build_bordero(page, web_download, attachment_download,
                           embedded=True, on_theme_change=theme_changed)
    inventory = build_inventory(page, download_file=attachment_download,
                                 available_width=lambda: page.width - sidebar.width - 90
                                 if isinstance(page.width, (int, float)) else None)
    financial_inventory = build_financial_inventory(page, download_file=attachment_download,
        available_width=lambda: page.width - sidebar.width - 90 if isinstance(page.width, (int, float)) else None)
    action_plan = build_action_plan(page, download_file=attachment_download,
        available_width=lambda: page.width - sidebar.width - 90 if isinstance(page.width, (int, float)) else None)
    cards = build_cards(page, download_file=attachment_download, upload_dir=card_upload_dir)
    flash_panel = build_flash(page, download_file=attachment_download, upload_dir=card_upload_dir,
                              available_width=lambda: page.width - sidebar.width - 48
                              if isinstance(page.width, (int, float)) else None)
    dda_panel = build_dda(page, download_file=attachment_download, upload_dir=card_upload_dir,
                          available_width=lambda: page.width - sidebar.width - 48
                          if isinstance(page.width, (int, float)) else None)

    panels = {
        "/bordero": bordero.control,
        "/inventario": inventory.control,
        "/inventario/financeiro": financial_inventory.control,
        "/inventario/plano-acao": action_plan.control,
        "/cartoes": cards.control,
        "/flash": flash_panel.control,
        "/dda": dda_panel.control,
    }
    page.title = "Carmel • Portal de automações"

    def route_changed(_):
        if page.route not in ("/", *panels):
            page.go("/")
            return
        body.content = panels[page.route] if page.route in panels else home()
        navigation()
        page.update()

    page.on_route_change = route_changed

    def resized(_):
        if emblem.visible != emblem_fits():
            navigation()
            sidebar.update()
        if page.route == "/":
            body.content = home()
            page.update()
            return
        inventory_changed = inventory.resize()
        financial_changed = financial_inventory.resize()
        action_changed = action_plan.resize()
        flash_changed = flash_panel.resize() if hasattr(flash_panel, "resize") else False
        dda_changed = dda_panel.resize() if hasattr(dda_panel, "resize") else False
        if inventory_changed or financial_changed or action_changed or flash_changed or dda_changed:
            page.update()

    page.on_resized = resized
    page.add(ft.Row([sidebar, body], expand=True, spacing=0, vertical_alignment=ft.CrossAxisAlignment.STRETCH))

    async def breathe():
        # A single failed update (e.g. while the menu is rebuilt) must not stop the animation;
        # only a closed browser session fails repeatedly and ends the loop.
        nonlocal emblem_frame
        failures = 0
        while failures < 5:
            await asyncio.sleep(BREATH_SECONDS)
            emblem_frame = 1 - emblem_frame
            if not emblem.visible:
                continue
            emblem.opacity, emblem.scale, emblem.offset = EMBLEM_FRAMES[emblem_frame]
            try:
                emblem.update()
                failures = 0
            except Exception:
                failures += 1

    page.run_task(breathe)
    if page.route not in ("/", *panels):
        page.go("/")
    else:
        route_changed(None)
