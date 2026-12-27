"""The query service over HTTP. Open /docs in a browser to try it."""
from typing import Annotated

from fastapi import FastAPI, HTTPException, Query

from clinical.query import REFUSED, Filters, QueryService


def create_app(output):
    service = QueryService(output)
    app = FastAPI(title="Mini Clinical Data Platform",
                  description="Counts patients. Never returns individual records.")

    @app.get("/count")
    def count(filters: Annotated[Filters, Query()]):
        """Count patients matching every filter. Counts that could expose someone get a 403."""
        patients = service.count(filters)
        if patients is None:
            raise HTTPException(status_code=403, detail=REFUSED)
        return {"patients": patients}

    @app.get("/codes")
    def codes(search: Annotated[str, Query(min_length=3)]):
        """Find the code for a diagnosis, lab test or drug by part of its name."""
        return service.codes(search)

    return app
