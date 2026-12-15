"""Portal restrito ao Inventário, para setores fora do financeiro.

Monta apenas as três telas do Inventário, com os mesmos dados do portal
financeiro. As telas dos outros módulos não são criadas nesta sessão, então
nenhuma rota leva a elas.
"""

import flet as ft

from automations.inventario.action_panel import main as build_action_plan
from automations.inventario.financial_panel import main as build_financial_inventory
from automations.inventario.panel import main as build_inventory
from portal.theme import DARK, FONTS, LIGHT, PAGE_PADDING, PRIMARY, build_theme, get_palette

HOME = "/inventario"


def main(page, attachment_download=None):
    dark = True
    page.title = "Carmel • Inventário"
    page.theme_mode = ft.ThemeMode.DARK
    page.bgcolor = DARK["background"]
    page.padding = 0
    page.fonts = {**(page.fonts if isinstance(page.fonts, dict) else {}), **FONTS}
    page.theme = build_theme(PRIMARY, LIGHT)
    page.dark_theme = build_theme("#9F9385", DARK)

    def available_width():
        return page.width - 90 if isinstance(page.width, (int, float)) else None

    inventory = build_inventory(page, download_file=attachment_download, available_width=available_width)
    financial = build_financial_inventory(page, download_file=attachment_download,
                                          available_width=available_width)
    action_plan = build_action_plan(page, download_file=attachment_download, available_width=available_width)
    views = (inventory, financial, action_plan)
    panels = {
        "/inventario": inventory.control,
        "/inventario/financeiro": financial.control,
        "/inventario/plano-acao": action_plan.control,
    }
    top_bar = ft.Container()
    body = ft.Container(expand=True)

    def toggle_theme(_):
        nonlocal dark
        dark = not dark
        page.theme_mode = ft.ThemeMode.DARK if dark else ft.ThemeMode.LIGHT
        page.bgcolor = get_palette(dark)["background"]
        for view in views:
            view.apply_theme(dark)
        render_top_bar()
        page.update()

    def render_top_bar():
        colors = get_palette(dark)
        top_bar.bgcolor = colors["surface"]
        top_bar.border = ft.border.only(bottom=ft.BorderSide(1, colors["border"]))
        top_bar.padding = ft.padding.symmetric(horizontal=PAGE_PADDING, vertical=8)
        top_bar.content = ft.Row([
            ft.Image(src="/carmel-logo.png", width=132, height=40, fit=ft.ImageFit.CONTAIN,
                     color="#FFFFFF" if dark else None,
                     color_blend_mode=ft.BlendMode.SRC_IN if dark else None,
                     semantics_label="Carmel Hotéis"),
            ft.Container(expand=True),
            ft.TextButton("Modo claro" if dark else "Modo escuro",
                          icon=ft.Icons.LIGHT_MODE_OUTLINED if dark else ft.Icons.DARK_MODE_OUTLINED,
                          icon_color=colors["warning"] if dark else colors["info"],
                          style=ft.ButtonStyle(color=colors["muted"]), on_click=toggle_theme),
        ], vertical_alignment=ft.CrossAxisAlignment.CENTER)

    def route_changed(_):
        if page.route not in panels:
            page.go(HOME)
            return
        body.content = panels[page.route]
        page.update()

    def resized(_):
        if any([view.resize() for view in views]):
            page.update()

    page.on_route_change = route_changed
    page.on_resized = resized
    render_top_bar()
    page.add(ft.Column([top_bar, body], expand=True, spacing=0))
    if page.route not in panels:
        page.go(HOME)
    else:
        route_changed(None)
