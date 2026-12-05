# ruff: noqa: E501 · plantilla PUBLICADA en el repo comprobador (sin datos de negocio) · solo librería estándar + gh del runner
"""AVISO del comprobador externo: una incidencia asignada al dueño (segundo canal · el primero es el correo del run fallido).

Lee estado.json (lo escribe comprobador.py) y, con el gh del runner (GITHUB_TOKEN · permisos issues: write):
  ROJO / SIN_DATO → la incidencia VIVA (la abierta más nueva con la etiqueta) lleva en su cuerpo el estado de la última pasada y una
                    marca oculta con el conjunto de robots en rojo y la hora del último grito · si no hay ninguna abierta, la ABRE.
  OK / AVISO      → CIERRA las abiertas con un comentario (todos los robots vuelven a latir).
3-dic-2026 (tarea ADS-03DIC-EL-HOMBRE-MUERTO-NO-AVISO-DEL-VIGIA-DE-CAMPANA-PARADA-…):
  · LO NUEVO GRITA, LO CRÓNICO NO: se COMENTA (notificación) y el run FALLA (correo de GitHub) solo cuando el conjunto de robots en rojo
    CAMBIA respecto a la pasada anterior (entra uno o sale uno), nombrando el que entra, o como recordatorio una vez cada 24 h si sigue
    igual. Un rojo que sigue igual solo reescribe el cuerpo de la incidencia (sin correo). Caso 1-3 dic: 107 pasadas rojas seguidas por
    los mismos robots taparon al vigía de campaña parada, que calló 30-40 h sin que nada lo distinguiera.
  · TOPE DE COMENTARIOS: GitHub corta los comentarios a las 2.500 por incidencia (la #19 llegó el 28-nov y desde entonces cada aviso
    fallaba). Si comentar falla por el tope o por una incidencia bloqueada, se cierra la vieja (con nota si se puede) y se abre una NUEVA
    con la misma etiqueta, y se sigue avisando ahí.
  · NUNCA EN SILENCIO: escribe en GITHUB_OUTPUT `gritar=si|no` y `aviso=ok|fallo`; el último paso del workflow falla si hay que gritar o
    si el aviso no llegó · sin poder leer las incidencias, gritar=si (sin dato nunca es silencio).
Nunca revienta (exit 0 siempre): el veredicto del run lo decide el último paso del workflow. decidir(), rojos_de(), decidir_grito() y
es_tope_de_comentarios() son puras y se prueban en Q-Node (tests/test_guardian_hombre_muerto.py).
"""
from __future__ import annotations

import datetime as dt
import json
import os
import re
import subprocess
import sys

ETIQUETA = "hombre-muerto"
RECORDATORIO_H = 24.0   # un rojo que sigue igual vuelve a gritar una vez al día: nunca cada 15 min, nunca jamás
MARCA = "qnode-estado"
_RE_MARCA = re.compile(r"<!--\s*" + MARCA + r"\s+(\{.*?\})\s*-->", re.S)
SENALES_TOPE = ("2500 comments", "2,500 comments", "commenting is disabled", "is locked", "issue is locked")
PIE = "_Lo escribe el comprobador externo del hombre muerto de Q-Node (github-actions[bot])._"


def decidir(veredicto: str, n_abiertas: int, lista_ok: bool = True) -> str:
    """'abrir' | 'comentar' | 'cerrar' | 'nada' · la ley: rojo o sin dato avisan; verde o aviso cierran lo abierto ·
    si NO se pudo leer la lista de issues (lista_ok False) no se toca nada: jamás una issue duplicada por un fallo de la API."""
    if not lista_ok:
        return "nada"
    if veredicto in ("ROJO", "SIN_DATO"):
        return "comentar" if n_abiertas else "abrir"
    return "cerrar" if n_abiertas else "nada"


def rojos_de(st: dict) -> list[str]:
    """El conjunto de robots en rojo de esta pasada (lo que se compara con la anterior): mudos + fallos · un rojo o sin dato sin robots
    nombrados (nadie late · buzón ilegible) cuenta como una entrada propia «(VEREDICTO)» · verde o aviso = conjunto vacío."""
    veredicto = str(st.get("veredicto") or "SIN_DATO")
    if veredicto not in ("ROJO", "SIN_DATO"):
        return []
    nombres = sorted({str(x) for x in list(st.get("mudos") or []) + list(st.get("fallos") or [])})
    return nombres or [f"({veredicto})"]


def leer_marca(cuerpo: str | None) -> dict | None:
    """La marca oculta del cuerpo de la incidencia viva ({rojos, grito_utc}) · None si no la hay o es basura (= pasada anterior desconocida)."""
    m = _RE_MARCA.search(cuerpo or "")
    if not m:
        return None
    try:
        d = json.loads(m.group(1))
    except json.JSONDecodeError:
        return None
    return d if isinstance(d, dict) and isinstance(d.get("rojos"), list) else None


def poner_marca(rojos: list[str], grito_utc: str) -> str:
    return f"<!-- {MARCA} {json.dumps({'rojos': list(rojos), 'grito_utc': grito_utc}, ensure_ascii=False)} -->"


def _parse(ts):
    try:
        t = dt.datetime.fromisoformat(str(ts))
        return t if t.tzinfo else t.replace(tzinfo=dt.timezone.utc)
    except (TypeError, ValueError):
        return None


def decidir_grito(veredicto: str, rojos: list[str], previo: dict | None, now: dt.datetime) -> dict:
    """¿Grita esta pasada? {gritar, entran, salen, por} · por: 'verde' | 'nuevo' (no había estado anterior) | 'cambio' (entra o sale un
    robot del rojo) | 'recordatorio' (sigue igual y el último grito tiene ≥24 h o no se lee) | 'sin_cambios' (rojo crónico: NO grita)."""
    if veredicto not in ("ROJO", "SIN_DATO"):
        return {"gritar": False, "entran": [], "salen": [], "por": "verde"}
    if previo is None:
        return {"gritar": True, "entran": list(rojos), "salen": [], "por": "nuevo"}
    antes = {str(x) for x in previo.get("rojos") or []}
    ahora = set(rojos)
    entran, salen = sorted(ahora - antes), sorted(antes - ahora)
    if entran or salen:
        return {"gritar": True, "entran": entran, "salen": salen, "por": "cambio"}
    t = _parse(previo.get("grito_utc"))
    if t is None or (now - t).total_seconds() / 3600.0 >= RECORDATORIO_H:
        return {"gritar": True, "entran": [], "salen": [], "por": "recordatorio"}
    return {"gritar": False, "entran": [], "salen": [], "por": "sin_cambios"}


def es_tope_de_comentarios(salida: str | None) -> bool:
    """¿El fallo al comentar es el tope de 2.500 comentarios de GitHub o una incidencia bloqueada? (entonces se rota a una nueva)."""
    s = (salida or "").lower()
    return any(x in s for x in SENALES_TOPE)


def cabecera_grito(g: dict, rojos: list[str]) -> str:
    if g["por"] in ("nuevo", "cambio"):
        partes = ([f"🔴 **entra en rojo: {', '.join(g['entran'])}**"] if g["entran"] else []) + ([f"🟢 sale del rojo: {', '.join(g['salen'])}"] if g["salen"] else [])
        siguen = sorted(set(rojos) - set(g["entran"]))
        return " · ".join(partes + ([f"siguen en rojo: {', '.join(siguen)}"] if siguen else []))
    if g["por"] == "recordatorio":
        return f"⏰ recordatorio diario: sigue en rojo, sin cambios: {', '.join(rojos)}"
    return f"rojo sin cambios (no se repite el correo): {', '.join(rojos)}" if rojos else ""


def _gh(args: list[str], entrada: str | None = None) -> tuple[int, str]:
    try:
        r = subprocess.run(["gh", *args], input=entrada, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=60, check=False)
        return r.returncode, (r.stdout if r.returncode == 0 else (r.stderr or r.stdout)).strip()
    except Exception as e:  # noqa: BLE001
        return 1, f"{type(e).__name__}: {str(e)[:120]}"


def _salidas(gritar: bool, aviso_ok: bool, entran: list[str]) -> None:
    """GITHUB_OUTPUT del paso: lo lee el último paso del workflow (falla si gritar=si o aviso=fallo · sin salidas = falla)."""
    ruta = os.environ.get("GITHUB_OUTPUT")
    if ruta:
        with open(ruta, "a", encoding="utf-8") as fh:
            fh.write(f"gritar={'si' if gritar else 'no'}\naviso={'ok' if aviso_ok else 'fallo'}\nentran={' '.join(entran)[:200]}\n")


def abrir(repo: str, dueno: str, veredicto: str, motivo: str, cuerpo: str, gh) -> str | None:
    """Abre la incidencia con la etiqueta y la asigna al dueño · devuelve su URL o None si GitHub no la abrió."""
    gh(["label", "create", ETIQUETA, "-R", repo, "--color", "B60205", "--force", "--description", "aviso del hombre muerto: un robot de Q-Node calla o acabó mal"])
    titulo = f"🫀 Hombre muerto: {veredicto} · {motivo[:80]}"
    code, out = gh(["issue", "create", "-R", repo, "--title", titulo, "--body", cuerpo, "--label", ETIQUETA])
    if code != 0:
        print("⛔ no se pudo abrir la incidencia: " + out)
        return None
    print("incidencia abierta: " + out)
    if dueno:  # asignar APARTE: si el dueño no es asignable (organización) la incidencia sigue abierta igual
        c2, o2 = gh(["issue", "edit", out.strip().split("/")[-1], "-R", repo, "--add-assignee", dueno])
        print(f"asignada a {dueno}" if c2 == 0 else f"⚠️ sin asignar a {dueno}: {o2[:80]}")
    return out.strip()


def rotar(n: int, repo: str, dueno: str, veredicto: str, motivo: str, cuerpo: str, run_url: str, gh) -> str | None:
    """La incidencia #n ya no admite comentarios (tope de 2.500 de GitHub o bloqueada): se cierra con nota si se puede (si no, sin nota) y
    se abre una NUEVA con la misma etiqueta, donde sigue el aviso · devuelve la URL de la nueva o None (aviso fallido: el run falla)."""
    nota = f"🔁 Esta incidencia llegó al tope de comentarios de GitHub (o está bloqueada): se cierra y el aviso sigue en una incidencia nueva con la etiqueta `{ETIQUETA}`.\n\nRun: {run_url}"
    code, out = gh(["issue", "close", str(n), "-R", repo, "--comment", nota])
    if code != 0:
        code, out = gh(["issue", "close", str(n), "-R", repo])
    print(f"incidencia #{n} cerrada por el tope de comentarios" if code == 0 else f"⚠️ no se pudo cerrar #{n} ({out[:80]}): se abre la nueva igual")
    return abrir(repo, dueno, veredicto, motivo, cuerpo + f"\n\n_Sigue de #{n} (tope de comentarios de GitHub o incidencia bloqueada)._", gh)


def main(gh=None, now: dt.datetime | None = None) -> int:
    gh = gh or _gh
    now = now or dt.datetime.now(dt.timezone.utc)
    repo = os.environ.get("REPO") or os.environ.get("GITHUB_REPOSITORY") or ""
    dueno = os.environ.get("DUENO") or os.environ.get("GITHUB_REPOSITORY_OWNER") or ""
    run_url = os.environ.get("RUN_URL") or ""
    try:
        with open("estado.json", encoding="utf-8") as fh:
            st = json.load(fh)
    except (OSError, json.JSONDecodeError):
        st = {"veredicto": os.environ.get("VEREDICTO") or "SIN_DATO", "motivo": os.environ.get("RESUMEN") or "sin estado.json", "informe": ""}
    veredicto = str(st.get("veredicto") or "SIN_DATO")
    motivo = str(st.get("motivo", ""))
    code, out = gh(["issue", "list", "-R", repo, "--label", ETIQUETA, "--state", "open", "--json", "number,body"])
    lista_ok = code == 0
    try:  # la más nueva primero: es la VIVA (lleva la marca con el conjunto en rojo de la pasada anterior)
        abiertas = sorted(((int(x["number"]), str(x.get("body") or "")) for x in json.loads(out or "[]")), reverse=True) if lista_ok else []
    except (json.JSONDecodeError, KeyError, TypeError, ValueError):
        abiertas, lista_ok = [], False
    accion = decidir(veredicto, len(abiertas), lista_ok)
    rojos = rojos_de(st)
    previo = leer_marca(abiertas[0][1]) if abiertas else None
    grito = decidir_grito(veredicto, rojos, previo, now)
    aviso_ok = True
    if not lista_ok:  # sin poder leer las incidencias no se sabe si es nuevo: un rojo GRITA (sin dato nunca es silencio)
        print(f"no se pudo leer la lista de incidencias ({out[:120]}): no toco nada (sin duplicadas) · un rojo grita por el run")
        grito = {**grito, "gritar": veredicto in ("ROJO", "SIN_DATO")}
        aviso_ok = veredicto not in ("ROJO", "SIN_DATO")
    grito_utc = now.isoformat() if grito["gritar"] or not previo else str(previo.get("grito_utc") or now.isoformat())
    cabecera = cabecera_grito(grito, rojos)
    informe = f"```\n{st.get('informe', '')}\n```"
    cuerpo_vivo = (f"**{veredicto}** · {motivo}\n\n{cabecera}\n\nÚltima pasada: {now.isoformat()[:16]}Z · último grito (correo): {grito_utc[:16]}Z\n\n"
                   f"{informe}\n\nRun: {run_url}\n\n{PIE}\n\n{poner_marca(rojos, grito_utc)}")
    print(f"veredicto {veredicto} · incidencias abiertas {len(abiertas)} · acción: {accion} · gritar: {'sí' if grito['gritar'] else 'no'} ({grito['por']})")
    if accion == "abrir":
        aviso_ok = abrir(repo, dueno, veredicto, motivo, cuerpo_vivo, gh) is not None
    elif accion == "comentar":
        viva = abiertas[0][0]
        for n, _ in abiertas[1:]:  # sobrantes (duplicadas o una vieja que no se pudo cerrar): se cierran, nunca se comentan
            c, o = gh(["issue", "close", str(n), "-R", repo])
            print(f"incidencia sobrante #{n} cerrada (sigue en #{viva})" if c == 0 else f"⚠️ no se pudo cerrar la sobrante #{n}: {o[:80]}")
        if grito["gritar"]:
            code, out = gh(["issue", "comment", str(viva), "-R", repo, "--body", f"{cabecera}\n\n**{veredicto}** · {motivo}\n\n{informe}\n\nRun: {run_url}\n\n{PIE}"])
            if code == 0:
                print(f"incidencia #{viva} comentada")
            elif es_tope_de_comentarios(out):
                print(f"⚠️ #{viva} no admite más comentarios ({out[:100]}): se rota a una incidencia nueva")
                aviso_ok, viva = rotar(viva, repo, dueno, veredicto, motivo, cuerpo_vivo, run_url, gh) is not None, None
            else:
                print("⛔ no se pudo comentar: " + out)
                aviso_ok = False
        if viva is not None:  # el estado vivo y la marca van en el CUERPO (no notifica · no cuenta para el tope de comentarios)
            code, out = gh(["issue", "edit", str(viva), "-R", repo, "--body", cuerpo_vivo])
            print(f"incidencia #{viva}: estado vivo al día" if code == 0 else f"⚠️ no se pudo poner al día el cuerpo de #{viva}: {out[:100]} (la pasada siguiente volverá a gritar)")
    elif accion == "cerrar":
        for n, _ in abiertas:
            gh(["issue", "comment", str(n), "-R", repo, "--body", f"✅ **{veredicto}** · {motivo} · todos los robots vuelven a latir.\n\nRun: {run_url}"])
            code, out = gh(["issue", "close", str(n), "-R", repo])
            if code == 0:
                print(f"incidencia #{n} cerrada")
                continue
            # 4-dic · mesa del cierre (hallazgo 3): si no se puede cerrar, la vuelta a verde se apunta en la marca (rojos vacíos) para
            # que la RECAÍDA del mismo robot vuelva a gritar, y la pasada falla para reintentar el cierre · kill-test
            # tests/test_guardian_hombre_muerto.py::test_kt_4dic_cierre_fallido_no_tapa_la_recaida_del_mismo_robot
            aviso_ok = False   # (ancla CIERRE-FALLIDO-NO-TAPA)
            c2, o2 = gh(["issue", "edit", str(n), "-R", repo, "--body",
                         f"✅ **{veredicto}** · {motivo} · todos los robots vuelven a latir (la incidencia no se pudo cerrar: se reintenta)."
                         f"\n\nRun: {run_url}\n\n{PIE}\n\n{poner_marca([], now.isoformat())}"])
            print(f"⛔ no se pudo cerrar #{n}: {out[:120]} · " + ("marca puesta en verde: la recaída volverá a gritar" if c2 == 0
                                                               else f"tampoco se pudo poner la marca en verde ({o2[:80]})"))
    _salidas(grito["gritar"], aviso_ok, grito["entran"])
    return 0


if __name__ == "__main__":
    sys.exit(main())
