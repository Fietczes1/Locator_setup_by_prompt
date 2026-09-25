"""Command-line example: python main.py URL CSV ELEMENT PROMPT."""
import argparse
import sys
from contextlib import nullcontext

import agentql

from playwright.sync_api import sync_playwright
from local_html_navigation import local_html_navigation
from self_healing import (
    AgentQLPage,
    find_element,
    static_substitute_of_get_by_propmpt,
    test_job_title as check_job_title,
)
import pytest


def main(
        base_url: str = None,
        verification_url: str = None,
        csv_file_name: str = None,
        name: str = None,
        prompt: str = None,
        *, locator_check=None, local_html=False, browser_channel=None):
    parser = argparse.ArgumentParser(description=__doc__)

    if len(sys.argv) == 6:
        for argument in ("url", "url_2" ,"csv_path", "element_name", "prompt"):
            parser.add_argument(argument)
        args = parser.parse_args()
    else:
        for elements in [base_url,
        verification_url,
        csv_file_name,
        name,
        prompt]:
            sys.argv.append(elements)
        for argument in ("url", "url_2" ,"csv_path", "element_name", "prompt"):
            parser.add_argument(argument)
        args = parser.parse_args()

    with sync_playwright() as pw:
        with pw.chromium.launch(headless=False, channel=browser_channel) as browser:
            page = agentql.wrap(browser.new_page()) if local_html else browser.new_page()
            navigation = (
                local_html_navigation(page)
                if local_html else nullcontext(page)
            )
            with navigation:
                locator = find_element(page, **vars(args))
                if locator_check is not None:
                    locator_check(locator)
                print(locator.evaluate("el => el.outerHTML"))


if __name__ == "__main__":
    job_fields = {
        "name": [
            #"job_title",
            "company_name",
            # "location",
            # "job_metadata",
            # "tech_stack_and_skills",
            # "salary_range",
            # "expiration_or_timing",
            # "description"
        ],
        "prompt": [
            #"Extract the exact job title from the job advertisement.",
            "Extract the name of the company offering the position.",
            # "Extract the job location, including city, country, and remote or hybrid work options.",
            # "Extract job metadata as JSON, including seniority level, employment type, contract type, working hours, and work model.",
            # "Extract the required and optional technologies, programming languages, frameworks, tools, and technical skills. Return structured JSON with separate lists for required and optional skills.",
            # "Extract the advertised salary range, including minimum and maximum salary, currency, payment period, and gross or net information.",
            # "Extract the application deadline, publication date, expiration date, or other relevant recruitment timing information.",
            # "Extract the full job description, including responsibilities, requirements, qualifications, and benefits."
        ]
    }

    Base_URL = "https://www.pracuj.pl/praca/qa-engineer-krakow-aleja-jana-pawla-ii-43b,oferta,1005058514?s=3079e0da&searchId=MTc4OTY3MjM2ODk1Ny4wOTcy"
    Verification_URL = "https://www.pracuj.pl/praca/qa-tester-testerka-kozy-pow-bielski-teczowa-2b,oferta,1005050375?sug=arch_oferta_bd_4"
    CSV_file_name = "test_csv.csv"

    for elemnets in range(len(job_fields["name"])):
        main(Base_URL, Verification_URL, CSV_file_name, job_fields["name"][elemnets], job_fields["prompt"][elemnets] ,locator_check=check_job_title, local_html=True, browser_channel="chrome")

# @pytest.mark.parametrize(
#     ("url, csv_path, element_name, prompt"),"https://www.pracuj.pl/praca/qa-engineer-krakow-aleja-jana-pawla-ii-43b,oferta,1005058514?s=3079e0da&searchId=MTc4OTY3MjM2ODk1Ny4wOTcy",
#     "test_csv.csv",
#     "Job_Title",
#     "Znajdź nazwę stanowiska pracy lub tytuł ogłoszenia")

@pytest.fixture(scope="function")
def fake_sys_args(monkeypatch):
    monkeypatch.setattr(sys, "argv",
["main.py",
    "https://www.pracuj.pl/praca/qa-engineer-krakow-aleja-jana-pawla-ii-43b,oferta,1005058514?s=3079e0da&searchId=MTc4OTY3MjM2ODk1Ny4wOTcy",
    "https://www.pracuj.pl/praca/senior-qa-manual-tester-wroclaw,oferta,1005047745?sug=oferta_bottom_bd_6",
    "test_csv.csv",
    "Job_Title",
    "Znajdź nazwę stanowiska pracy lub tytuł ogłoszenia",],)

def test_typical_scenario(fake_sys_args, monkeypatch):
    monkeypatch.setattr(
        AgentQLPage,
        "get_by_prompt",
        static_substitute_of_get_by_propmpt,
    )
    main(locator_check=check_job_title, local_html=True, browser_channel="chrome")
