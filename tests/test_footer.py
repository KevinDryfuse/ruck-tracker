"""The footer of each page, and the link to the Instagram page in it."""

import pytest

PAGES = ["/", "/rucks", "/tally", "/gear", "/admin", "/no-such-page"]

LINK = '<a href="https://www.instagram.com/example.handle_1/" target="_blank" rel="me noopener">a midnight hike</a>'


@pytest.mark.parametrize("path", PAGES)
def test_footer_has_no_instagram_link_without_a_handle(make_app, client_for, path):
    response = client_for(make_app()).get(path)

    assert "The desk" in response.text
    assert "instagram" not in response.text.lower()


@pytest.mark.parametrize("path", PAGES)
def test_footer_links_to_the_instagram_page(make_app, client_for, path):
    app = make_app(instagram_handle="example.handle_1")

    response = client_for(app).get(path)

    assert f"Also on Instagram: {LINK}" in response.text


def test_footer_shows_the_words_from_the_settings(make_app, client_for):
    app = make_app(instagram_handle="example.handle_1", instagram_name="night miles")

    assert ">night miles</a>" in client_for(app).get("/").text


def test_footer_keeps_markup_out_of_the_words(make_app, client_for):
    app = make_app(instagram_handle="example.handle_1", instagram_name="<b>night</b>")

    text = client_for(app).get("/").text

    assert "<b>night</b>" not in text
    assert "&lt;b&gt;night&lt;/b&gt;" in text
