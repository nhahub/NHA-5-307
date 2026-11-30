from selenium import webdriver
from selenium.webdriver.chrome.options import Options
from bs4 import BeautifulSoup
import time
from selenium.webdriver.chrome.service import Service
from webdriver_manager.chrome import ChromeDriverManager
import json
import csv
import random
import re


def classify_posted_date(date_text: str) -> str:
    if not date_text or date_text.strip().upper() == "N/A":
        return "unknown"

    text = re.sub(r"\s+", " ", date_text.lower()).strip()

    if any(k in text for k in ["just now", "today", "minute", "hour"]):
        return "fresh"

    match = re.search(r"\b(\d+|a|an|one)\s+(day|week|month|year)s?\s+ago\b", text)
    if match:
        num_str, unit = match.group(1), match.group(2)
        num = int(num_str) if num_str.isdigit() else 1
        if unit == "day" and num <= 1:
            return "fresh"
        return "older"

    return "unknown"


options = Options()
# options.add_argument("--headless") # if you don't want to open chrome
options.add_argument("--disable-gpu")
options.add_argument("--no-sandbox")
# to hide that we using selenium
options.add_argument("--disable-blink-features=AutomationControlled")
options.add_experimental_option("excludeSwitches", ["enable-automation"])
options.add_experimental_option('useAutomationExtension', False)

# Open CSV File
csv_file = open("wuzzuf_jobs11.csv", "w", encoding="utf-8-sig", newline="")
csv_writer = csv.writer(csv_file)
csv_writer.writerow(["Job Title", "Company", "Location", "Type", "Posted Date", "Skills", "Link"])

driver = webdriver.Chrome(
    service=Service(ChromeDriverManager().install()),
    options=options
)

all_jobs = []
try:
    Jobs_Names = ["Data Engineer"]
    for query in Jobs_Names:
        formatted_query = query.replace(" ", "%20")
        start_num = 0

        while True:
            url = f"https://wuzzuf.net/search/jobs?q={formatted_query}&start={start_num}&a=hpb"
            driver.get(url)
            sleep_time = random.uniform(13, 20)
            print("Loading The Page")
            time.sleep(sleep_time)
            driver.execute_script("window.scrollTo(0, 400);")
            time.sleep(2)
            src = driver.page_source

            soup = BeautifulSoup(src, "lxml")
            job_cards = soup.find_all("div", class_="css-pkv5jc")
            print(f"we found this {len(job_cards)} job")
            if len(job_cards) == 0:
                print(f"Finished all the page {query}")
                break

            page_job_info = []
            for job in job_cards:
                # Job Title
                title_tag = job.find("h2", class_="css-s5fwzh")
                job_title = title_tag.text.strip() if title_tag else "N/A"

                # Link
                link_tag = title_tag.find("a") if title_tag else None
                job_link = "https://wuzzuf.net" + link_tag["href"] if link_tag else "N/A"

                # Company
                company_tag = job.find("a", class_="css-ipsyv7")
                company_name = company_tag.text.strip() if company_tag else "N/A"

                # Location
                location_tag = job.find("span", class_="css-16x61xq")
                job_location = location_tag.text.strip() if location_tag else "N/A"

                # Job Type
                type_tag = job.find("span", class_="css-uc9rga")
                job_type = type_tag.text.strip() if type_tag else "N/A"

                # Posted Date (from outside card inside div.css-1k5ee52)
                meta_div = job.find("div", class_="css-1k5ee52")
                date_tag = meta_div.find("div", class_=["css-eg55jf", "css-1jldrig"]) if meta_div else None
                card_posted_date = date_tag.text.strip() if date_tag else "N/A"

                status = classify_posted_date(card_posted_date)
                if status != "fresh":
                    print(f"Skipping job ({card_posted_date})")
                    continue

                page_job_info.append({
                    "title": job_title,
                    "company": company_name,
                    "location": job_location,
                    "type": job_type,
                    "posted_date": card_posted_date,
                    "link": job_link
                })

            for item in page_job_info:
                if item["link"] == "N/A":
                    continue
                try:
                    driver.get(item["link"])
                    time.sleep(random.uniform(3, 5))

                    detail_src = driver.page_source
                    detail_soup = BeautifulSoup(detail_src, "lxml")

                    detail_date_tag = detail_soup.find("span", class_="css-154erwh")
                    job_posted_date = detail_date_tag.text.strip() if detail_date_tag else item["posted_date"]

                    skills_tags = detail_soup.find_all("a", class_="css-g65o95")
                    skills_list = [s.text.strip() for s in skills_tags] if skills_tags else []
                    skills_str = ", ".join(skills_list) if skills_list else "N/A"

                    item["posted_date"] = job_posted_date
                    item["skills"] = skills_str
                    print("we got date and skills")
                except Exception as e:
                    print(f"problem while scrapping the data{e}")
                    item["skills"] = "N/A"

                csv_writer.writerow([
                    item["title"],
                    item["company"],
                    item["location"],
                    item["type"],
                    item["posted_date"],
                    item["skills"],
                    item["link"]
                ])
                all_jobs.append(item)

            start_num += 1

        print("Stop to not get banned")
        time.sleep(sleep_time)

    with open("wuzzuf_jobs11.json", "w", encoding="utf-8") as json_file:
        json.dump(all_jobs, json_file, ensure_ascii=False, indent=4)

    print("Saved Successfully")
finally:
    csv_file.close()
    driver.quit()