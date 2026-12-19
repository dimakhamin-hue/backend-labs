from fastapi import FastAPI

app = FastAPI(title="Сервис отчётов")
events = []


@app.get("/health")
def health():
    return {"status": "ok"}


@app.post("/events", status_code=201)
def add_event(event: dict):
    events.append(event)
    print("событие:", event, flush=True)
    return {"count": len(events)}


@app.get("/summary")
def summary():
    return {"events": len(events)}