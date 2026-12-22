from pydantic import AnyHttpUrl

from world_check_mcp.upstream import WebApp


def test_a_case_page_is_the_link_that_opened_a_case_in_world_check_one() -> None:
    web_app = WebApp(url=AnyHttpUrl("https://risk.lseg.com"))

    assert web_app.case_page("5jb75ywl8gqg1l7bgl5uvh76x") == (
        "https://risk.lseg.com/#/accelus/fsp/%7B%22location%22%3A%22%3Flocale%3Den-US%23%2Ffsp"
        "%2Fcase%2F5jb75ywl8gqg1l7bgl5uvh76x%2Fview%2Fsummary%22%7D"
    )


def test_a_record_page_is_the_link_that_opened_a_record_in_world_check_one() -> None:
    web_app = WebApp(url=AnyHttpUrl("https://risk.lseg.com"))

    assert web_app.record_page("e_tr_wci_8008986") == (
        "https://risk.lseg.com/#/accelus/fsp/%7B%22location%22%3A%22%3Flocale%3Den-US%23%2Ffsp"
        "%2Fquickid%2Fe_tr_wci_8008986%22%7D"
    )


def test_a_page_keeps_the_host_it_is_configured_with() -> None:
    web_app = WebApp(url=AnyHttpUrl("https://worldcheck.example.com/"))

    assert web_app.record_page("e_1").startswith("https://worldcheck.example.com/#/accelus/fsp/")


def test_a_matches_page_opens_the_world_check_tab_of_a_case() -> None:
    web_app = WebApp(url=AnyHttpUrl("https://risk.lseg.com"))

    assert web_app.matches_page("sys-1").endswith("%2Fcase%2Fsys-1%2Fview%2Fworldcheck%22%7D")


def test_an_audit_page_opens_the_audit_tab_of_a_case() -> None:
    web_app = WebApp(url=AnyHttpUrl("https://risk.lseg.com"))

    assert web_app.audit_page("sys-1").endswith("%2Fcase%2Fsys-1%2Fview%2Faudit%22%7D")
