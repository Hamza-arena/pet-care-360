"""Marketing surfaces: SEO meta, sitemap/robots, honest structured data."""


def test_home_has_meta_description_and_og(client):
    html = client.get("/").get_data(as_text=True)
    assert 'name="description"' in html
    assert 'property="og:title"' in html
    assert 'rel="canonical"' in html
    assert '"@type":"WebSite"' in html


def test_robots_and_sitemap(client):
    robots = client.get("/robots.txt")
    assert robots.status_code == 200
    assert b"Sitemap:" in robots.data
    assert b"Disallow: /dashboard" in robots.data
    sitemap = client.get("/sitemap.xml")
    assert sitemap.status_code == 200
    body = sitemap.get_data(as_text=True)
    assert "/find-a-clinic" in body and "/for-clinics" in body
    # Demo listings must never be indexed.
    assert "demo-" not in body


def test_demo_clinic_profile_has_no_fake_schema(client):
    html = client.get("/clinics/demo-greenpaws-f7").get_data(as_text=True)
    assert "VeterinaryCare" not in html
    assert 'name="description"' in html


def test_for_clinics_software_schema(client):
    html = client.get("/for-clinics").get_data(as_text=True)
    assert "SoftwareApplication" in html
    assert 'name="description"' in html


def test_home_services_faq_and_sticky_cta(client):
    html = client.get("/").get_data(as_text=True)
    assert 'id="services"' in html and 'id="faq"' in html
    assert "sticky-mobile-cta" in html
    assert "data-home-filter=\"vaccination\"" in html


def test_whatsapp_links_prefilled(client):
    html = client.get("/").get_data(as_text=True)
    assert "wa.me/" in html and "text=Assalam-o-Alaikum" in html


def test_claim_clinic_page_and_submit(client):
    html = client.get("/claim-clinic").get_data(as_text=True)
    assert "Claim request" in html and "verification" in html.lower()
    resp = client.post("/claim-clinic", data={
        "clinic_name": "Test Vet Clinic", "owner_name": "Test Owner",
        "whatsapp": "+923000000000", "city": "Lahore",
        "species_served": "both",
    }, follow_redirects=True)
    assert resp.status_code == 200
    assert "claim request mil gayi" in resp.get_data(as_text=True)


def test_pricing_payback_and_recalls(client):
    assert "paybackCalculator" in client.get("/pricing").get_data(as_text=True)
    assert 'id="recalls"' in client.get("/for-clinics").get_data(as_text=True)


def test_meta_description_not_rendered_in_body(client):
    html = client.get("/claim-clinic").get_data(as_text=True)
    body = html.split("<body", 1)[1]
    assert "Apni vet clinic ko PetCare360 map par claim karein" not in body


def test_demo_profile_noindex_and_wa_source_code(client):
    html = client.get("/clinics/demo-greenpaws-f7").get_data(as_text=True)
    assert 'name="robots" content="noindex"' in html
    home = client.get("/").get_data(as_text=True)
    assert "%5BMAP%5D" in home
