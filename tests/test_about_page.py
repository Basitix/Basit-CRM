from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]


def test_about_page_is_available_and_shows_product_details():
    app_js = (ROOT / "app/static/js/app.js").read_text()
    css = (ROOT / "app/static/css/app.css").read_text()
    translations = (ROOT / "app/static/js/i18n.js").read_text()

    assert app_js.count('{ id: "about", labelKey: "about", render: renderAbout }') == 2
    assert "About Basit CRM" in app_js
    assert "v1.0.4" in app_js
    assert "December 1, 2026" in app_js
    assert "All rights reserved. Copying, sharing, or redistributing this software without prior written permission from the company is prohibited." in app_js
    assert "جميع الحقوق محفوظة. يُمنع نسخ أو مشاركة أو إعادة توزيع هذا البرنامج دون إذن كتابي مسبق من الشركة." in (ROOT / "app/static/js/ar_dict.js").read_text()
    assert "wa.me/201020889951" in app_js
    assert "contact.sief232mohamed@gmail.com" in app_js
    assert "basitix.github.io/Basitix-website/ar/" in app_js
    assert 'about: "About"' in translations
    assert 'width: min(100%, 720px)' in css
