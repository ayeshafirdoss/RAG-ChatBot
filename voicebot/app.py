from fastapi import FastAPI, WebSocket, WebSocketDisconnect
import json

from event_handler import handle_event

app = FastAPI()

@app.websocket("/ws")
async def websocket_endpoint(ws: WebSocket):
    await ws.accept()

    try:
        while True:
            message = await ws.receive()

            if message["type"] == "websocket.disconnect":
                print("Client disconnected")
                break

            if message.get("text"):
                try:
                    msg = json.loads(message["text"])
                    await handle_event(ws, msg)
                except json.JSONDecodeError:
                    print("Invalid JSON, skipping")

    except WebSocketDisconnect:
        print("Client disconnected (normal)")

    except Exception as e:
        print("Closed:", e)

if __name__ == "__main__": 
    import uvicorn 
    uvicorn.run("app:app", host="0.0.0.0", port=8000, reload=False)