from dataclasses import replace

import httpx

from .analysts import analyze
from .models import blank
from .providers import Provider
from .reports import report_page
from .web import settings

SAMPLES = (
    {"title": "Campus accessibility mapper", "category": "College project",
     "details": {"description": "Map accessible routes across one campus.", "problem": "Step-free routes are hard to find.",
                 "solution": "Walk and verify routes before publishing a map.", "users": "Students and visitors with mobility needs."}},
    {"title": "Fixlane home services", "category": "Local business",
     "details": {"description": "A managed booking line for appliance repair in one part of Muzaffarpur.",
                 "problem": "Customers struggle to judge technician reliability before making a booking.",
                 "solution": "Pilot a phone-first booking service with a written quote and vetted technicians.",
                 "users": "Apartment households in two neighborhoods.", "market": "Muzaffarpur, India.",
                 "team": "One dispatcher and two independent technicians.", "pricing": "Fee paid per completed service call.",
                 "assumptions": "Households will accept a booking fee and technicians will honor the quoted slot.",
                 "timeline": "Two-week concierge pilot before public launch.", "technology": "Booking form and shared service ledger.",
                 "dependencies": "Technician availability and customer support coverage."},
     "financials": {"budget": 180000, "burn": 38000, "price": 450, "revenue": 27000, "customers": 60,
                    "cac": 120, "launch_delay": 1, "team_size": 3}},
    {"title": "Clinic appointment handoff", "category": "Startup",
     "details": {"description": "Schedule appointments with small clinics.", "problem": "Patients wait for phone confirmation.",
                 "solution": "Confirm appointment requests through a clinic dashboard.", "users": "Receptionists and patients.",
                 "legal": "Review the handling of contact information and minimize stored appointment data."}},
    {"title": "Freelancer scope ledger", "category": "SaaS product",
     "details": {"description": "Record client approvals and changes to scope.", "problem": "Untracked changes delay billing.",
                 "solution": "Make change approvals link-based and export a client-facing ledger.", "users": "Independent designers."}},
)


async def sample_report(request):
    config = replace(settings(request), provider="mock", model="")
    value = {**blank(), **SAMPLES[1]}
    async with httpx.AsyncClient() as client:
        report = await analyze({"project": value, "documents": []}, 42, 500, Provider(config, client), lambda _: None)
    return report_page(request, {"data": report}, sample=True)
