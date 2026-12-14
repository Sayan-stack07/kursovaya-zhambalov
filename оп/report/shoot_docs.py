from pathlib import Path

from playwright.sync_api import sync_playwright

OUT = Path(__file__).resolve().parent / "figures" / "fig3_1_swagger.png"

with sync_playwright() as pw:
    browser = pw.chromium.launch()
    page = browser.new_page(viewport={"width": 780, "height": 900},
                            device_scale_factor=3)
    page.goto("http://127.0.0.1:8000/docs", wait_until="networkidle")
    page.wait_for_selector(".opblock")
    page.add_style_tag(content="""
        body { background: #ffffff !important; }
        .swagger-ui { background: #ffffff !important; }
        .swagger-ui .topbar { display: none; }
        .swagger-ui .wrapper { max-width: none !important; padding: 0 6px !important; }
        .swagger-ui .info { margin: 8px 0 4px 0 !important; }
        .swagger-ui .info .title { font-size: 20px !important; }
        .swagger-ui .info .title small { font-size: 10px !important; }
        .swagger-ui .scheme-container { display: none; }
        .swagger-ui .opblock-tag { margin: 4px 0 2px 0 !important; padding: 2px 0 !important; }
        .swagger-ui .opblock-tag span { font-size: 14px !important; }
        .swagger-ui .opblock { margin: 0 0 3px 0 !important; }
        .swagger-ui .opblock .opblock-summary { padding: 4px 6px !important; }
        .swagger-ui .opblock .opblock-summary-method { min-width: 58px !important;
            font-size: 11px !important; padding: 4px 0 !important; }
        .swagger-ui .opblock .opblock-summary-path { font-size: 13px !important; }
        .swagger-ui .opblock .opblock-summary-description { font-size: 12px !important; }
        .swagger-ui .opblock .opblock-summary-path__deprecated { font-size: 13px !important; }
    """)
    page.wait_for_timeout(500)
    box = page.evaluate("""() => {
        const ui = document.querySelector('.swagger-ui');
        const ops = document.querySelectorAll('.opblock');
        const last = ops[13].getBoundingClientRect();
        const first = ui.getBoundingClientRect();
        return {x: 0, y: first.y, width: 780, height: last.bottom - first.y - 1};
    }""")
    page.screenshot(path=str(OUT), clip=box)
    print(box, "aspect", round(box["width"] / box["height"], 2))
    browser.close()
