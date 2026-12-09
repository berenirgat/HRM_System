"""Single-command local prototype launcher for NexusHRM (Modules 1-3 + Platform Services)."""

from __future__ import annotations

import uvicorn

from platform_shared.event_bus import get_event_bus
from services.analytics.app import create_analytics_app
from services.core_hr.app import create_core_hr_app
from services.gateway.app import create_gateway_app
from services.identity.app import create_identity_app
from services.talent.app import create_talent_app


def build_prototype_app():
    bus = get_event_bus()
    identity_app = create_identity_app()
    core_hr_app = create_core_hr_app(event_bus=bus)
    talent_app = create_talent_app(event_bus=bus, core_hr_app=core_hr_app)
    analytics_app = create_analytics_app(event_bus=bus, core_hr_app=core_hr_app, talent_app=talent_app)
    return create_gateway_app(
        identity_app=identity_app,
        core_hr_app=core_hr_app,
        talent_app=talent_app,
        analytics_app=analytics_app,
    )


app = build_prototype_app()


if __name__ == "__main__":
    uvicorn.run("run_local:app", host="127.0.0.1", port=8000, reload=False)

