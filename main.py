"""Find a locator and print the matched element HTML."""
import argparse
import unittest
from contextlib import ExitStack, nullcontext
from functools import partial
from pathlib import Path
from tempfile import TemporaryDirectory

from playwright.sync_api import sync_playwright
from local_html_navigation import local_html_navigation
from self_healing import (
    find_element,
    static_substitute_of_get_by_propmpt,
    test_job_title as check_job_title,
)
import pytest

#Just for naming files
from datetime import datetime


def main(
        base_url: str,
        verification_url: str | None,
        csv_file_name: str,
        name: str,
        prompt: str,
        *, locator_check=None, local_html=False, browser_channel=None, resolver=None):
    with ExitStack() as snapshots, sync_playwright() as pw:
        with pw.chromium.launch(headless=False, channel=browser_channel) as browser:
            page = browser.new_context().new_page()
            with ExitStack() as stack:
                verification_navigation = nullcontext
                if local_html:
                    snapshot_dir = Path(snapshots.enter_context(TemporaryDirectory()))
                    stack.enter_context(
                        local_html_navigation(page, snapshot_path=snapshot_dir / "source.html")
                    )
                    if verification_url is not None:
                        verification_navigation = partial(
                            local_html_navigation,
                            snapshot_path=snapshot_dir / "verification.html",
                        )
                locator = find_element(
                    page, base_url, verification_url, csv_file_name, name, prompt,
                    verification_navigation=verification_navigation,
                    resolver=resolver,
                )
                if locator_check is not None:
                    locator_check(locator)
                print(locator.evaluate("el => el.outerHTML"))


def cli(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("base_url", metavar="URL")
    parser.add_argument("verification_url", metavar="VERIFICATION_URL")
    parser.add_argument("csv_file_name", metavar="CSV_PATH")
    parser.add_argument("name", metavar="ELEMENT_NAME")
    parser.add_argument("prompt", metavar="PROMPT")
    main(**vars(parser.parse_args(argv)))


def run_pracuj_demo():
    job_fields = {
        "name": [
            #"job_title",
            #"company_name",
            #"location",
            "job_metadata",
            "tech_stack_and_skills",
            "salary_range",
            "expiration_or_timing",
            "description"
        ],
        "prompt": [
            #"Extract the exact job title from the job advertisement.",
            #"Extract the name of the company offering the position.",
            #"Extract the job location, including city, country, and remote or hybrid work options.",
                        # JOB METADATA
            (
                "Locate the DOM container that groups job metadata, "
                "including seniority level, employment type, contract type, "
                "working hours, and work model. "
                "These values may appear as separate labels, badges, "
                "or text elements. Select the smallest common ancestor "
                "containing the relevant metadata rather than a single "
                "badge or value. Prefer the dedicated job details or "
                "metadata section over the entire job advertisement."
            ),
                        # TECH STACK AND SKILLS
            (
                "Locate the DOM section or smallest enclosing container "
                "containing the technologies, programming languages, "
                "frameworks, tools, and technical skills mentioned in "
                "the job advertisement, including required and optional "
                "skills where available. "
                "Skills may be distributed across lists, badges, "
                "paragraphs, or subsections. Select the container "
                "enclosing the complete relevant skills content rather "
                "than an individual skill or list item. "
                "Prefer a dedicated technologies, skills, or requirements "
                "section when one exists."
            ),
            "Extract the advertised salary range, including minimum and maximum salary, currency, payment period, and gross or net information.",
            "Extract the application deadline, publication date, expiration date, or other relevant recruitment timing information.",
            "Extract the full job description, including responsibilities, requirements, qualifications, and benefits."
        ]
    }

    Base_URL = "https://www.pracuj.pl/praca/senior-lead-automation-tester-in-python-krakow-fabryczna-1a,oferta,1005173921?s=96bd10f1&searchId=MTc5MzAzMjkxNTcyOS43ODE=&ref=top_boosterAI_L0_1_1_1"
    Verification_URL = "https://www.pracuj.pl/praca/qa-engineer-krakow-wielicka-28,oferta,1005161100?s=96bd10f1&searchId=MTc5MzAzMjkxNTcyOS43ODE=&ref=top_boosterAI_L0_2_1_1"
    CSV_file_name = "test_csv.csv"

    for elemnets in range(len(job_fields["name"])):
        main(Base_URL, Verification_URL, CSV_file_name, job_fields["name"][elemnets], job_fields["prompt"][elemnets] ,locator_check=check_job_title, local_html=True, browser_channel="chrome")

hitachi_job_fields = {
    "name": [
        "job_title",
        "company_name",
        "location",
        "job_metadata",
        "tech_stack_and_skills",
        "salary_range",
        "expiration_or_timing",
        "description"
    ],
    "prompt": [
        "Extract the exact job title from the job advertisement.",
        "Extract the name of the company offering the position.",
        "Extract the job location, including city, country, and remote or hybrid work options.",
                    # JOB METADATA
        (
            "Locate the DOM container that groups job metadata, "
            "including seniority level, employment type, contract type, "
            "working hours, and work model. "
            "These values may appear as separate labels, badges, "
            "or text elements. Select the smallest common ancestor "
            "containing the relevant metadata rather than a single "
            "badge or value. Prefer the dedicated job details or "
            "metadata section over the entire job advertisement."
        ),
                    # TECH STACK AND SKILLS
        (
            "Locate the DOM section or smallest enclosing container "
            "containing the technologies, programming languages, "
            "frameworks, tools, and technical skills mentioned in "
            "the job advertisement, including required and optional "
            "skills where available. "
            "Skills may be distributed across lists, badges, "
            "paragraphs, or subsections. Select the container "
            "enclosing the complete relevant skills content rather "
            "than an individual skill or list item. "
            "Prefer a dedicated technologies, skills, or requirements "
            "section when one exists."
        ),
        "Extract the advertised salary range, including minimum and maximum salary, currency, payment period, and gross or net information.",
        "Extract the application deadline, publication date, expiration date, or other relevant recruitment timing information.",
        "Extract the full job description, including responsibilities, requirements, qualifications, and benefits."
    ]
}

#Hitachi
def Call_of_try_for_Hitachi():
    job_fields = hitachi_job_fields

    Base_URL = "https://www.hitachienergy.com/pl/pl/careers/open-jobs/details/JID3-226845"
    Verification_URL = "https://www.hitachienergy.com/pl/pl/careers/open-jobs/details/JID3-227710"
    CSV_file_name = f"Hitachi_csv_{datetime.now().strftime("%Y-%m-%d_%H-%M-%S")}.csv"

    for elemnets in range(len(job_fields["name"])):
        main(Base_URL, Verification_URL, CSV_file_name, job_fields["name"][elemnets], job_fields["prompt"][elemnets] ,locator_check=check_job_title, local_html=True, browser_channel="chrome")

# @pytest.mark.parametrize(test_page_snapshot.htm
#     ("url, csv_path, element_name, prompt"),"https://www.pracuj.pl/praca/qa-engineer-krakow-aleja-jana-pawla-ii-43b,oferta,1005058514?s=3079e0da&searchId=MTc4OTY3MjM2ODk1Ny4wOTcy",
#     "test_csv.csv",
#     "Job_Title",
#     "Znajdź nazwę stanowiska pracy lub tytuł ogłoszenia")

@pytest.fixture
def typical_scenario_args():
    return (
        "https://www.pracuj.pl/praca/senior-lead-automation-tester-in-python-krakow-fabryczna-1a,oferta,1005173921?s=96bd10f1&searchId=MTc5MzAzMjkxNTcyOS43ODE=&ref=top_boosterAI_L0_1_1_1",
        "https://www.pracuj.pl/praca/qa-engineer-krakow-wielicka-28,oferta,1005161100?s=96bd10f1&searchId=MTc5MzAzMjkxNTcyOS43ODE=&ref=top_boosterAI_L0_2_1_1",
        f"test_csv_{datetime.now().strftime("%Y-%m-%d_%H-%M-%S")}.csv",
        "Job_Title",
        "Znajdź nazwę stanowiska pracy lub tytuł ogłoszenia",
    )


def test_typical_scenario(typical_scenario_args):
    main(
        *typical_scenario_args,
        locator_check=check_job_title,
        local_html=True,
        browser_channel="chrome",
        resolver=static_substitute_of_get_by_propmpt,
    )


@pytest.fixture(scope="session")
def hitachi_csv_file():
    return f"Hitachi_csv_{datetime.now().strftime('%Y-%m-%d_%H-%M-%S')}.csv"


@pytest.mark.parametrize(
    ("element_name", "prompt"),
    list(zip(hitachi_job_fields["name"], hitachi_job_fields["prompt"], strict=True)),
    ids=hitachi_job_fields["name"],
)


def test_hitachi(element_name, prompt, hitachi_csv_file):

    base_url = (
        "https://www.hitachienergy.com/pl/pl/careers/open-jobs/details/JID3-226845"
    )

    verification_url = (
        "https://www.hitachienergy.com/pl/pl/careers/open-jobs/details/JID3-227710"
    )

    main(
        base_url,
        verification_url,
        hitachi_csv_file,
        element_name,
        prompt,
        locator_check=check_job_title,
        local_html=True,
        browser_channel="chrome"
    )


if __name__ == "__main__":
    cli()
