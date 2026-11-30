"""Pantalla de pendientes (outbox): el gerente ve y reintenta lo que no llegó a MongoDB."""
from fastapi import APIRouter, Depends, Request
from fastapi.responses import RedirectResponse

from app.servicios import outbox
from app.web import avisar, render, sesion_actual

router = APIRouter()


def _avisar_resultados(request: Request, resultados: list[dict]) -> None:
    if not resultados:
        avisar(request, "No había pendientes por reintentar.")
        return
    ok = sum(r["ok"] for r in resultados)
    fallos = [r for r in resultados if not r["ok"]]
    texto = f"Reintentados {len(resultados)}: {ok} enviados a MongoDB"
    if fallos:
        texto += f", {len(fallos)} siguen fallando (#{fallos[0]['id']}: {fallos[0]['detalle'][:120]})"
    avisar(request, texto + ".", "error" if fallos else "ok")


@router.get("/pendientes")
def lista(request: Request, todos: bool = False, s: dict = Depends(sesion_actual)):
    # Sin requiere_rol a propósito: si otro rol entra, el SELECT lo rechaza PostgreSQL.
    return render(request, "pendientes.html", filas=outbox.listar(s["rol"], todos),
                  resumen=outbox.resumen(s["rol"]), todos=todos,
                  max_intentos=outbox.MAX_INTENTOS)


@router.post("/pendientes/reintentar")
def reintentar_todos(request: Request, s: dict = Depends(sesion_actual)):
    _avisar_resultados(request, outbox.procesar(s["rol"]))
    return RedirectResponse("/pendientes", status_code=303)


@router.post("/pendientes/{pendiente_id}/reintentar")
def reintentar_uno(request: Request, pendiente_id: int, s: dict = Depends(sesion_actual)):
    _avisar_resultados(request, outbox.procesar(s["rol"], pendiente_id))
    return RedirectResponse("/pendientes", status_code=303)
