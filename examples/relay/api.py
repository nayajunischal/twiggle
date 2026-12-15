import os
from pathlib import Path
from uuid import UUID

from fastapi import FastAPI, HTTPException
from pydantic import BaseModel, ConfigDict, Field
from store import connect, tickets

app = FastAPI(title="Relay")


class Ticket(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True, extra="forbid")
    customer: str = Field(min_length=1, max_length=64)
    subject: str = Field(min_length=1, max_length=140)
    urgent: bool = False


class Update(BaseModel):
    version: int = Field(ge=1)
    resolved: bool


@app.get("/api/tickets")
def queue():
    return tickets()


@app.post("/api/tickets", status_code=201)
def create(ticket: Ticket):
    with connect() as db:
        return db.execute(
            "INSERT INTO tickets (customer, subject, urgent) VALUES (%s, %s, %s) RETURNING *",
            (ticket.customer, ticket.subject, ticket.urgent),
        ).fetchone()


@app.patch("/api/tickets/{number}")
def resolve(number: int, update: Update):
    with connect() as db:
        row = db.execute(
            "UPDATE tickets SET resolved = %s, version = version + 1 "
            "WHERE id = %s AND version = %s RETURNING *",
            (update.resolved, number, update.version),
        ).fetchone()
        if row is None:
            raise HTTPException(409, "Ticket changed. Reload the queue and try again.")
        return row


# An API-only task can run with PostgreSQL alone.
if os.getenv("RELAY_REDIS"):
    from jobs import handoff

    @app.post("/api/handoffs", status_code=202)
    def generate():
        job = handoff.delay()
        if marker := os.getenv("RELAY_WORKER_REQUEST"):
            Path(marker).touch()
        return {"id": job.id}

    @app.get("/api/handoffs/{job_id}")
    def result(job_id: UUID):
        task = handoff.AsyncResult(str(job_id))
        if task.failed():
            raise HTTPException(503, "Handoff failed. Try again.")
        return {"sheet": task.result if task.successful() else None}
