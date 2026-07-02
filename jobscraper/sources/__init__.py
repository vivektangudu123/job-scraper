"""Job board scrapers. Each exposes scrape(keyword, location, cfg) -> list[Job]."""
from . import linkedin, indeed, naukri

SCRAPERS = {
    "linkedin": linkedin.scrape,
    "indeed": indeed.scrape,
    "naukri": naukri.scrape,
}
