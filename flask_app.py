"""
FIFA TPO — DB2 UADE
Flask web app (DER v2)
"""

from flask import Flask, render_template, jsonify, request
import psycopg2
from pymongo import MongoClient
from cassandra.cluster import Cluster
from neo4j import GraphDatabase
import redis

app = Flask(__name__)

# ── Conexiones ─────────────────────────────────────────────────
def get_pg():
    return psycopg2.connect(host="localhost", port=5432, dbname="fifa_db",
                            user="fifa", password="fifa123")

def get_mongo():
    return MongoClient("mongodb://localhost:27017/")["fifa_db"]

def get_cass():
    return Cluster(["localhost"]).connect("fifa")

def get_neo():
    return GraphDatabase.driver("bolt://localhost:7687", auth=("neo4j", "fifa1234"))

def get_redis():
    return redis.Redis(host="localhost", port=6379, db=0, decode_responses=True)

def pg_query(sql, params=None):
    conn = get_pg()
    cur  = conn.cursor()
    cur.execute(sql, params)
    rows = cur.fetchall()
    cur.close()
    conn.close()
    return rows

# ── Ruta principal ─────────────────────────────────────────────
@app.route("/")
def index():
    stats = {
        "ediciones": pg_query("SELECT COUNT(*) FROM edicion")[0][0],
        "equipos":   pg_query("SELECT COUNT(*) FROM equipo")[0][0],
        "jugadores": pg_query("SELECT COUNT(*) FROM jugador")[0][0],
        "partidos":  pg_query("SELECT COUNT(*) FROM partido")[0][0],
    }
    return render_template("index.html", stats=stats)

# ── CU1 — Goles por jugador en carrera mundialista (MongoDB) ───
@app.route("/api/cu1")
def cu1():
    limite = int(request.args.get("limite", 15))
    mongo  = get_mongo()
    pipeline = [
        {"$unwind": "$torneos"},
        {"$group": {
            "_id": {
                "player_id": "$player_id",
                "nombre":    "$nombre",
                "apellido":  "$apellido"
            },
            "total_goles":    {"$sum": "$torneos.goles"},
            "total_partidos": {"$sum": "$torneos.partidos"},
            "equipos":        {"$addToSet": "$torneos.equipo"}
        }},
        {"$match": {"total_goles": {"$gt": 0}}},
        {"$sort": {"total_goles": -1}},
        {"$limit": limite}
    ]
    def fmt_name(n, a):
        n = "" if not n or n == "not applicable" else n
        a = a or ""
        return f"{n} {a}".strip()

    return jsonify([{
        "jugador":  fmt_name(r['_id']['nombre'], r['_id']['apellido']),
        "goles":    r["total_goles"],
        "partidos": r["total_partidos"],
        "equipos":  r["equipos"]
    } for r in mongo.jugadores.aggregate(pipeline)])

# ── CU2 — Selecciones con más Copas del Mundo (Neo4j) ──────────
@app.route("/api/cu2")
def cu2():
    neo = get_neo()
    with neo.session() as s:
        rows = s.run("""
            MATCH (e:Equipo)-[:GANO]->(ed:Edicion)
            WITH e.nombre AS equipo, COUNT(ed) AS copas, COLLECT(ed.anio) AS anios
            RETURN equipo, copas, anios
            ORDER BY copas DESC
        """).data()
    neo.close()
    return jsonify([{
        "equipo": r["equipo"],
        "copas":  r["copas"],
        "anios":  sorted(r["anios"])
    } for r in rows])

# ── CU3 — Jugadores con más tarjetas (Cassandra) ───────────────
@app.route("/api/cu3")
def cu3():
    tipo   = request.args.get("tipo", "amarillas")   # "amarillas" o "rojas"
    limite = int(request.args.get("limite", 20))
    cass   = get_cass()

    # Sin ALLOW FILTERING — tabla dedicada orientada a esta consulta
    rows = cass.execute(
        "SELECT apellido, nombre, player_id, pais, amarillas, rojas FROM tarjetas_por_jugador"
    )

    acum = {}
    for r in rows:
        amarillas = r.amarillas or 0
        rojas     = r.rojas     or 0
        if tipo == "rojas":
            val = rojas
        elif tipo == "total":
            val = amarillas + rojas
        else:
            val = amarillas
        if val == 0:
            continue
        k = r.player_id or f"{r.apellido}_{r.nombre}"
        nom = "" if not r.nombre or r.nombre == "not applicable" else r.nombre
        ap  = r.apellido or ""
        if k not in acum:
            acum[k] = {"jugador": f"{nom} {ap}".strip(), "pais": r.pais, "tarjetas": 0}
        acum[k]["tarjetas"] += val

    resultado = sorted(acum.values(), key=lambda x: x["tarjetas"], reverse=True)[:limite]
    return jsonify(resultado)

# ── CU4 — Goles de un equipo por edición (Cassandra) ──────────
@app.route("/api/cu4")
def cu4():
    equipo = request.args.get("equipo", "Argentina") or request.args.get("pais", "Argentina")
    rows   = get_cass().execute(
        "SELECT anio, goles FROM stats_equipo_edicion WHERE pais = %s", (equipo,)
    )
    return jsonify([
        {"anio": r.anio, "goles": r.goles}
        for r in sorted(rows, key=lambda r: r.anio)
        if r.goles > 0
    ])

@app.route("/api/cu4/equipos")
@app.route("/api/cu4/paises")
def cu4_equipos():
    rows = pg_query("SELECT nombre FROM equipo ORDER BY nombre")
    return jsonify([r[0] for r in rows])

# ── CU5 — Subcampeonas múltiples veces (Neo4j) ────────────────
@app.route("/api/cu5")
def cu5():
    neo = get_neo()
    with neo.session() as s:
        rows = s.run("""
            MATCH (e:Equipo)-[:FUE_SUBCAMPEON]->(ed:Edicion)
            WITH e.nombre AS equipo, COUNT(ed) AS veces, COLLECT(ed.anio) AS anios
            WHERE veces > 1
            RETURN equipo, veces, anios
            ORDER BY veces DESC
        """).data()
    neo.close()
    return jsonify([{
        "equipo":   r["equipo"],
        "veces":    r["veces"],
        "ediciones": sorted(r["anios"])
    } for r in rows])

# ── CU6 — ≥N goles Y expulsados (MongoDB) ─────────────────────
@app.route("/api/cu6")
def cu6():
    min_goles = int(request.args.get("min_goles", 2))
    mongo = get_mongo()
    pipeline = [
        {"$project": {
            "nombre": 1, "apellido": 1,
            "total_goles": {"$sum": "$torneos.goles"},
            "total_rojas": {"$sum": "$torneos.rojas"}
        }},
        {"$match": {
            "total_goles": {"$gte": min_goles},
            "total_rojas": {"$gt": 0}
        }},
        {"$sort": {"total_goles": -1}}
    ]
    return jsonify([{
        "jugador": f"{r['nombre']} {r['apellido']}".strip(),
        "goles":   r["total_goles"],
        "rojas":   r["total_rojas"]
    } for r in mongo.jugadores.aggregate(pipeline)])

# ── CU7 — >2 Copas O >3 finales (PostgreSQL) ──────────────────
@app.route("/api/cu7")
def cu7():
    min_copas   = int(request.args.get("min_copas", 2))
    min_finales = int(request.args.get("min_finales", 3))
    rows = pg_query("""
        WITH stats AS (
            SELECT
                eq.nombre,
                COUNT(*) FILTER (WHERE ed.campeon_id    = eq.id_equipo) AS copas,
                COUNT(*) FILTER (WHERE ed.campeon_id    = eq.id_equipo
                                    OR ed.subcampeon_id = eq.id_equipo) AS finales
            FROM equipo eq
            JOIN edicion ed ON ed.campeon_id = eq.id_equipo
                            OR ed.subcampeon_id = eq.id_equipo
            GROUP BY eq.id_equipo, eq.nombre
        )
        SELECT nombre, copas, finales
        FROM stats
        WHERE copas > %s OR finales > %s
        ORDER BY copas DESC, finales DESC
    """, (min_copas, min_finales))
    return jsonify([{"equipo": r[0], "copas": r[1], "finales": r[2]} for r in rows])

# ── Status de todas las DBs ────────────────────────────────────
@app.route("/api/status")
def status():
    result = {}
    try:
        result["postgres"] = {"ok": True, "tablas": {
            t: pg_query(f"SELECT COUNT(*) FROM {t}")[0][0]
            for t in ["pais","ciudad","estadio","edicion","equipo","jugador",
                      "partido","partido_equipo","jugador_equipo_edicion","evento_partido"]
        }}
    except Exception as e:
        result["postgres"] = {"ok": False, "error": str(e)}
    try:
        mongo = get_mongo()
        result["mongodb"] = {"ok": True, "jugadores": mongo.jugadores.count_documents({})}
    except Exception as e:
        result["mongodb"] = {"ok": False, "error": str(e)}
    try:
        cass = get_cass()
        n = cass.execute("SELECT COUNT(*) FROM stats_jugador_edicion").one()[0]
        result["cassandra"] = {"ok": True, "filas": n}
    except Exception as e:
        result["cassandra"] = {"ok": False, "error": str(e)}
    try:
        neo = get_neo()
        with neo.session() as s:
            n = s.run("MATCH (n) RETURN COUNT(n) AS c").single()["c"]
        neo.close()
        result["neo4j"] = {"ok": True, "nodos": n}
    except Exception as e:
        result["neo4j"] = {"ok": False, "error": str(e)}
    try:
        red = get_redis()
        result["redis"] = {"ok": True, "keys": len(red.keys("*"))}
    except Exception as e:
        result["redis"] = {"ok": False, "error": str(e)}
    return jsonify(result)

if __name__ == "__main__":
    app.run(debug=True, port=5050)
