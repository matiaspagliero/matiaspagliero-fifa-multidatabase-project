import csv, os, psycopg2
from pymongo import MongoClient
from cassandra.cluster import Cluster
from neo4j import GraphDatabase
import redis

CSV = os.path.join(os.path.dirname(os.path.abspath(__file__)), "data")

def load(name):
    with open(os.path.join(CSV, name), encoding="utf-8") as f:
        return list(csv.DictReader(f))

# ── Conexiones ────────────────────────────────────────────────
PG    = psycopg2.connect(host="localhost", port=5432, dbname="fifa_db",
                         user="fifa", password="fifa123")
PG.autocommit = False
pg    = PG.cursor()

MONGO = MongoClient("mongodb://localhost:27017/")
mdb   = MONGO["fifa_db"]

CASS  = Cluster(["localhost"]).connect()

NEO   = GraphDatabase.driver("bolt://localhost:7687", auth=("neo4j", "fifa1234"))

REDIS = redis.Redis(host="localhost", port=6379, db=0, decode_responses=True)

def pg_one(sql, params=None):
    pg.execute(sql, params)
    return pg.fetchone()[0]


# POSTGRESQL

# ── 1. Países (desde teams.csv — country por equipo) ──────────

teams_raw = [t for t in load("teams.csv") if t["mens_team"] == "1"]
paises_nombres = set()
for t in teams_raw:
    # el país del equipo se puede deducir del nombre del equipo o federation
    paises_nombres.add(t["team_name"])
# también países sede desde tournaments y stadiums
tournaments_raw = [t for t in load("tournaments.csv") if "Women" not in t["tournament_name"]]
for t in tournaments_raw:
    paises_nombres.add(t["host_country"])
stadiums_raw = load("stadiums.csv")
for s in stadiums_raw:
    paises_nombres.add(s["country_name"])

pais_id = {}
for nombre in sorted(paises_nombres):
    pid = pg_one(
        "INSERT INTO pais(nombre) VALUES (%s) ON CONFLICT (nombre) DO UPDATE SET nombre=EXCLUDED.nombre RETURNING id_pais",
        (nombre,)
    )
    pais_id[nombre] = pid



# ── 2. Equipos ────────────────────────────────────────────────

equipo_id = {}
for t in teams_raw:
    nombre = t["team_name"]
    codigo = t["team_code"]
    # el país del equipo = mismo nombre que el equipo (son selecciones nacionales)
    pid = pais_id.get(nombre)
    if not pid:
        pid = pg_one(
            "INSERT INTO pais(nombre, codigo) VALUES (%s,%s) ON CONFLICT (nombre) DO UPDATE SET nombre=EXCLUDED.nombre RETURNING id_pais",
            (nombre, codigo)
        )
        pais_id[nombre] = pid
    eid = pg_one(
        "INSERT INTO equipo(id_pais, nombre, codigo) VALUES (%s,%s,%s) RETURNING id_equipo",
        (pid, nombre, codigo)
    )
    equipo_id[t["team_id"]] = eid



# ── 3. Ciudades ───────────────────────────────────────────────

ciudad_id = {}
for s in stadiums_raw:
    pid = pais_id.get(s["country_name"])
    if not pid:
        continue
    key = (s["city_name"], pid)
    if key not in ciudad_id:
        cid = pg_one(
            "INSERT INTO ciudad(nombre, id_pais) VALUES (%s,%s) ON CONFLICT (nombre, id_pais) DO UPDATE SET nombre=EXCLUDED.nombre RETURNING id_ciudad",
            (s["city_name"], pid)
        )
        ciudad_id[key] = cid



# ── 4. Estadios ───────────────────────────────────────────────

estadio_id = {}
for s in stadiums_raw:
    pid = pais_id.get(s["country_name"])
    cid = ciudad_id.get((s["city_name"], pid)) if pid else None
    if not cid:
        continue
    cap = int(s["stadium_capacity"]) if s["stadium_capacity"].isdigit() else None
    eid = pg_one(
        "INSERT INTO estadio(nombre, id_ciudad, capacidad) VALUES (%s,%s,%s) RETURNING id_estadio",
        (s["stadium_name"], cid, cap)
    )
    estadio_id[s["stadium_id"]] = eid



# ── 4. Ediciones ──────────────────────────────────────────────

edicion_id = {}
for t in tournaments_raw:
    eid = pg_one(
        """INSERT INTO edicion(tournament_id, anio, fecha_inicio, fecha_fin)
           VALUES (%s,%s,%s,%s) RETURNING id_edicion""",
        (t["tournament_id"], int(t["year"]), t["start_date"], t["end_date"])
    )
    edicion_id[t["tournament_id"]] = eid



# ── 5. Países sede ────────────────────────────────────────────

host_raw = load("host_countries.csv")
for h in host_raw:
    tid = h["tournament_id"]
    eid = edicion_id.get(tid)
    pid = pais_id.get(h["team_name"])
    if not pid:
        pid = pg_one(
            "INSERT INTO pais(nombre) VALUES (%s) ON CONFLICT (nombre) DO UPDATE SET nombre=EXCLUDED.nombre RETURNING id_pais",
            (h["team_name"],)
        )
        pais_id[h["team_name"]] = pid
    if eid and pid:
        pg.execute(
            "INSERT INTO edicion_pais_host(id_edicion, id_pais) VALUES (%s,%s) ON CONFLICT DO NOTHING",
            (eid, pid)
        )

# ── 6. Jugadores ──────────────────────────────────────────────

players_raw = [p for p in load("players.csv") if p["female"] == "0"]
jugador_id = {}
for p in players_raw:
    jid = pg_one(
        """INSERT INTO jugador(player_id, nombre, apellido, fecha_nacimiento)
           VALUES (%s,%s,%s,%s) RETURNING id_jugador""",
        (p["player_id"],
         p["given_name"]  or None,
         p["family_name"] or None,
         p["birth_date"] if p["birth_date"] and p["birth_date"] not in ("not available", "") else None)
    )
    jugador_id[p["player_id"]] = jid



# ── 7. Grupos ─────────────────────────────────────────────────

groups_raw = load("groups.csv")
grupo_id = {}
for g in groups_raw:
    if g["stage_name"] != "group stage":
        continue
    tid = g["tournament_id"]
    eid = edicion_id.get(tid)
    if not eid:
        continue
    gid = pg_one(
        "INSERT INTO grupo(id_edicion, nombre) VALUES (%s,%s) RETURNING id_grupo",
        (eid, g["group_name"])
    )
    grupo_id[(tid, g["group_name"])] = gid



# ── 7b. Equipos en grupos ─────────────────────────────────────

gs_raw = load("group_standings.csv")
for gs in gs_raw:
    tid  = gs["tournament_id"]
    gnom = gs["group_name"]
    gid  = grupo_id.get((tid, gnom))
    eid  = equipo_id.get(gs["team_id"])
    if gid and eid:
        pg.execute(
            "INSERT INTO grupo_equipo(id_grupo, id_equipo) VALUES (%s,%s) ON CONFLICT DO NOTHING",
            (gid, eid)
        )

# ── 8. Partidos ───────────────────────────────────────────────

matches_raw = load("matches.csv")
partido_id  = {}

for m in matches_raw:
    tid   = m["tournament_id"]
    eid   = edicion_id.get(tid)
    if not eid:
        continue
    sid   = estadio_id.get(m["stadium_id"])
    gnom  = m.get("group_name", "")
    gid   = grupo_id.get((tid, gnom)) if gnom and gnom != "not applicable" else None
    hora  = m["match_time"] if m["match_time"] else None
    fase  = m["stage_name"]
    extra = m["extra_time"] == "1"
    pen   = m["penalty_shootout"] == "1"

    pid = pg_one(
        """INSERT INTO partido(match_id, id_edicion, id_estadio, id_grupo,
                               fecha, hora, fase, tiempo_extra, penales)
           VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s) RETURNING id_partido""",
        (m["match_id"], eid, sid, gid,
         m["match_date"], hora, fase, extra, pen)
    )
    partido_id[m["match_id"]] = pid



# ── 9. Partido_Equipo ─────────────────────────────────────────

ta_raw = load("team_appearances.csv")
for ta in ta_raw:
    mid  = ta["match_id"]
    pid  = partido_id.get(mid)
    eid  = equipo_id.get(ta["team_id"])
    if not pid or not eid:
        continue
    cond = "local" if ta["home_team"] == "1" else "visitante"
    goles = int(ta["goals_for"]) if ta["goals_for"].isdigit() else 0
    pen   = int(ta["penalties_for"]) if ta["penalties_for"].isdigit() else 0
    res   = ta["result"] if ta["result"] in ("win","lose","draw") else None
    pg.execute(
        """INSERT INTO partido_equipo(id_partido, id_equipo, condicion, goles, penales_gol, resultado)
           VALUES (%s,%s,%s,%s,%s,%s) ON CONFLICT DO NOTHING""",
        (pid, eid, cond, goles, pen, res)
    )



# ── 10. Alineaciones (jugador_partido) ────────────────────────

pa_raw = load("player_appearances.csv")
loaded_jp = 0
for pa in pa_raw:
    mid = pa["match_id"]
    pid = partido_id.get(mid)
    jid = jugador_id.get(pa["player_id"])
    eid = equipo_id.get(pa["team_id"])
    if not pid or not jid or not eid:
        continue
    titular = pa["starter"] == "1"
    pg.execute(
        """INSERT INTO jugador_partido(id_jugador, id_partido, id_equipo, numero_camiseta, posicion, titular)
           VALUES (%s,%s,%s,%s,%s,%s) ON CONFLICT DO NOTHING""",
        (jid, pid, eid,
         int(pa["shirt_number"]) if pa["shirt_number"].isdigit() else None,
         pa["position_name"] or None, titular)
    )
    loaded_jp += 1



# ── 11. Eventos (goles + tarjetas) ────────────────────────────

goals_raw = load("goals.csv")
for g in goals_raw:
    mid = g["match_id"]
    pid = partido_id.get(mid)
    jid = jugador_id.get(g["player_id"])
    eid = equipo_id.get(g["team_id"])
    if not pid:
        continue
    tipo = "gol_propio" if g["own_goal"] == "1" else ("penal" if g["penalty"] == "1" else "gol")
    min_r = int(g["minute_regulation"]) if g["minute_regulation"].isdigit() else None
    min_s = int(g["minute_stoppage"])   if g["minute_stoppage"].isdigit()   else 0
    pg.execute(
        """INSERT INTO evento_partido(id_partido, id_jugador, id_equipo, tipo_evento, minuto, minuto_adicional)
           VALUES (%s,%s,%s,%s,%s,%s)""",
        (pid, jid, eid, tipo, min_r, min_s)
    )


bookings_raw = load("bookings.csv")
for b in bookings_raw:
    mid = b["match_id"]
    pid = partido_id.get(mid)
    jid = jugador_id.get(b["player_id"])
    eid = equipo_id.get(b["team_id"])
    if not pid:
        continue
    if b["yellow_card"] == "1" and b["second_yellow_card"] == "1":
        tipo = "segunda_amarilla"
    elif b["red_card"] == "1":
        tipo = "roja"
    else:
        tipo = "amarilla"
    min_r = int(b["minute_regulation"]) if b["minute_regulation"].isdigit() else None
    min_s = int(b["minute_stoppage"])   if b["minute_stoppage"].isdigit()   else 0
    pg.execute(
        """INSERT INTO evento_partido(id_partido, id_jugador, id_equipo, tipo_evento, minuto, minuto_adicional)
           VALUES (%s,%s,%s,%s,%s,%s)""",
        (pid, jid, eid, tipo, min_r, min_s)
    )



# ── 12. Squads → jugador_equipo_edicion ───────────────────────

squads_raw = load("squads.csv")

# Primero construir base desde squads (número de camiseta y posición)
jee_base = {}
for s in squads_raw:
    tid = s["tournament_id"]
    eid_t = edicion_id.get(tid)
    jid   = jugador_id.get(s["player_id"])
    eqid  = equipo_id.get(s["team_id"])
    if not eid_t or not jid or not eqid:
        continue
    key = (jid, eqid, eid_t)
    jee_base[key] = {
        "numero": int(s["shirt_number"]) if s["shirt_number"].isdigit() else None,
        "posicion": s["position_name"] or None
    }

# Agregar stats desde eventos


# goles por jugador/edición (solo goles propios no cuentan para el jugador)
pg.execute("""
    SELECT ep.id_jugador, ep.id_equipo, p.id_edicion, COUNT(*) as total
    FROM evento_partido ep
    JOIN partido p ON p.id_partido = ep.id_partido
    WHERE ep.tipo_evento IN ('gol','penal')
      AND ep.id_jugador IS NOT NULL
    GROUP BY ep.id_jugador, ep.id_equipo, p.id_edicion
""")
goles_jee = {(r[0],r[1],r[2]): r[3] for r in pg.fetchall()}

# tarjetas amarillas
pg.execute("""
    SELECT ep.id_jugador, ep.id_equipo, p.id_edicion, COUNT(*) as total
    FROM evento_partido ep
    JOIN partido p ON p.id_partido = ep.id_partido
    WHERE ep.tipo_evento = 'amarilla'
      AND ep.id_jugador IS NOT NULL
    GROUP BY ep.id_jugador, ep.id_equipo, p.id_edicion
""")
amarillas_jee = {(r[0],r[1],r[2]): r[3] for r in pg.fetchall()}

# tarjetas rojas (roja directa + segunda amarilla)
pg.execute("""
    SELECT ep.id_jugador, ep.id_equipo, p.id_edicion, COUNT(*) as total
    FROM evento_partido ep
    JOIN partido p ON p.id_partido = ep.id_partido
    WHERE ep.tipo_evento IN ('roja','segunda_amarilla')
      AND ep.id_jugador IS NOT NULL
    GROUP BY ep.id_jugador, ep.id_equipo, p.id_edicion
""")
rojas_jee = {(r[0],r[1],r[2]): r[3] for r in pg.fetchall()}

# partidos jugados
pg.execute("""
    SELECT jp.id_jugador, jp.id_equipo, p.id_edicion, COUNT(*) as total
    FROM jugador_partido jp
    JOIN partido p ON p.id_partido = jp.id_partido
    GROUP BY jp.id_jugador, jp.id_equipo, p.id_edicion
""")
partidos_jee = {(r[0],r[1],r[2]): r[3] for r in pg.fetchall()}

# Unión de todas las keys
all_keys = set(jee_base.keys()) | set(goles_jee.keys()) | set(amarillas_jee.keys()) | \
           set(rojas_jee.keys()) | set(partidos_jee.keys())


for key in all_keys:
    jid, eqid, eid_t = key
    base  = jee_base.get(key, {})
    pg.execute(
        """INSERT INTO jugador_equipo_edicion
           (id_jugador, id_equipo, id_edicion, numero_camiseta, posicion,
            goles, amarillas, rojas, partidos_jugados)
           VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s)
           ON CONFLICT DO NOTHING""",
        (jid, eqid, eid_t,
         base.get("numero"), base.get("posicion"),
         goles_jee.get(key, 0),
         amarillas_jee.get(key, 0),
         rojas_jee.get(key, 0),
         partidos_jee.get(key, 0))
    )

# ── 13. Campeones y subcampeones en edicion ───────────────────

# Campeón desde tournaments.csv winner
winner_map = {t["tournament_id"]: t["winner"] for t in tournaments_raw}

# Subcampeón = equipo que perdió la final (stage_name='final')
matches_dict = {m["match_id"]: m for m in matches_raw}
for m in matches_raw:
    if m["stage_name"] != "final":
        continue
    tid  = m["tournament_id"]
    eid  = edicion_id.get(tid)
    if not eid:
        continue
    winner_name = winner_map.get(tid, "")
    # Identificar equipo ganador y perdedor
    home_name = m["home_team_name"]
    away_name = m["away_team_name"]
    home_eid  = equipo_id.get(m["home_team_id"])
    away_eid  = equipo_id.get(m["away_team_id"])

    if not home_eid or not away_eid:
        continue

    # En 1950 no hay 'final', el campeon viene de tournaments.csv
    if m["result"] == "home team win":
        camp_eid = home_eid
        sub_eid  = away_eid
    elif m["result"] == "away team win":
        camp_eid = away_eid
        sub_eid  = home_eid
    else:
        # Penales — usar winner_map
        if winner_name in (home_name, m["home_team_code"]):
            camp_eid = home_eid
            sub_eid  = away_eid
        else:
            camp_eid = away_eid
            sub_eid  = home_eid

    pg.execute(
        "UPDATE edicion SET campeon_id=%s, subcampeon_id=%s WHERE id_edicion=%s",
        (camp_eid, sub_eid, eid)
    )

# 1950 no tiene partido 'final' — cargar manualmente
eid_1950 = edicion_id.get("WC-1950")
if eid_1950:
    uru_eid = next((v for k,v in equipo_id.items()
                    if k in [t["team_id"] for t in teams_raw if t["team_name"]=="Uruguay"]), None)
    bra_eid = next((v for k,v in equipo_id.items()
                    if k in [t["team_id"] for t in teams_raw if t["team_name"]=="Brazil"]), None)
    if uru_eid and bra_eid:
        pg.execute(
            "UPDATE edicion SET campeon_id=%s, subcampeon_id=%s WHERE id_edicion=%s",
            (uru_eid, bra_eid, eid_1950)
        )

PG.commit()



# MONGODB — 


pg.execute("""
    SELECT
        j.player_id,
        j.nombre,
        j.apellido,
        j.fecha_nacimiento,
        eq.nombre   AS equipo,
        eq.codigo   AS codigo_equipo,
        ed.anio,
        jee.numero_camiseta,
        jee.posicion,
        jee.goles,
        jee.asistencias,
        jee.amarillas,
        jee.rojas,
        jee.partidos_jugados
    FROM jugador_equipo_edicion jee
    JOIN jugador j  ON jee.id_jugador = j.id_jugador
    JOIN equipo  eq ON jee.id_equipo  = eq.id_equipo
    JOIN edicion ed ON jee.id_edicion = ed.id_edicion
    ORDER BY j.id_jugador, ed.anio
""")
rows = pg.fetchall()

jugadores_mongo = {}
for (player_id, nombre, apellido, fnac, equipo, codigo, anio,
     camiseta, posicion, goles, asistencias, amarillas, rojas, partidos) in rows:
    if player_id not in jugadores_mongo:
        jugadores_mongo[player_id] = {
            "player_id":        player_id,
            "nombre":           nombre,
            "apellido":         apellido,
            "fecha_nacimiento": str(fnac) if fnac else None,
            "torneos": []
        }
    jugadores_mongo[player_id]["torneos"].append({
        "anio":           anio,
        "equipo":         "Germany" if equipo == "West Germany" else equipo,
        "codigo":         codigo,
        "camiseta":       camiseta,
        "posicion":       posicion,
        "goles":          goles,
        "asistencias":    asistencias,
        "amarillas":      amarillas,
        "rojas":          rojas,
        "partidos":       partidos
    })

mdb.jugadores.drop()
if jugadores_mongo:
    mdb.jugadores.insert_many(list(jugadores_mongo.values()))
    mdb.jugadores.create_index("player_id")
    mdb.jugadores.create_index("apellido")



# CASSANDRA 


CASS.execute("""
    CREATE KEYSPACE IF NOT EXISTS fifa
    WITH replication = {'class':'SimpleStrategy','replication_factor':1}
""")
CASS.set_keyspace("fifa")

CASS.execute("DROP TABLE IF EXISTS stats_jugador_edicion")
CASS.execute("""
    CREATE TABLE stats_jugador_edicion (
        pais        TEXT,
        anio        INT,
        apellido    TEXT,
        nombre      TEXT,
        player_id   TEXT,
        goles       INT,
        amarillas   INT,
        rojas       INT,
        partidos    INT,
        PRIMARY KEY ((pais, anio), apellido, nombre, player_id)
    )
""")

CASS.execute("DROP TABLE IF EXISTS stats_equipo_edicion")
CASS.execute("""
    CREATE TABLE stats_equipo_edicion (
        pais        TEXT,
        anio        INT,
        goles       INT,
        amarillas   INT,
        rojas       INT,
        partidos    INT,
        PRIMARY KEY (pais, anio)
    )
""")

pg.execute("""
    SELECT
        eq.nombre AS pais,
        ed.anio,
        j.apellido,
        j.nombre,
        j.player_id,
        jee.goles,
        jee.amarillas,
        jee.rojas,
        jee.partidos_jugados
    FROM jugador_equipo_edicion jee
    JOIN jugador j  ON jee.id_jugador = j.id_jugador
    JOIN equipo  eq ON jee.id_equipo  = eq.id_equipo
    JOIN edicion ed ON jee.id_edicion = ed.id_edicion
""")
cass_rows = pg.fetchall()
for pais, anio, apellido, nombre, player_id, goles, amarillas, rojas, partidos in cass_rows:
    pais = "Germany" if pais == "West Germany" else pais
    CASS.execute(
        """INSERT INTO stats_jugador_edicion
           (pais, anio, apellido, nombre, player_id, goles, amarillas, rojas, partidos)
           VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s)""",
        (pais, anio,
         apellido or "", nombre or "", player_id or "",
         goles, amarillas, rojas, partidos)
    )

# Totales por equipo/edición
pg.execute("""
    SELECT eq.nombre, ed.anio,
           SUM(jee.goles), SUM(jee.amarillas), SUM(jee.rojas), SUM(jee.partidos_jugados)
    FROM jugador_equipo_edicion jee
    JOIN equipo  eq ON jee.id_equipo  = eq.id_equipo
    JOIN edicion ed ON jee.id_edicion = ed.id_edicion
    GROUP BY eq.nombre, ed.anio
""")
for pais, anio, goles, amarillas, rojas, partidos in pg.fetchall():
    pais = "Germany" if pais == "West Germany" else pais
    CASS.execute(
        "INSERT INTO stats_equipo_edicion(pais,anio,goles,amarillas,rojas,partidos) VALUES (%s,%s,%s,%s,%s,%s)",
        (pais, anio, int(goles or 0), int(amarillas or 0), int(rojas or 0), int(partidos or 0))
    )



# ── Tabla dedicada para ranking de tarjetas (CU3 sin ALLOW FILTERING) ──
CASS.execute("DROP TABLE IF EXISTS fifa.tarjetas_por_jugador")
CASS.execute("""
    CREATE TABLE fifa.tarjetas_por_jugador (
        player_id   TEXT,
        nombre      TEXT,
        apellido    TEXT,
        pais        TEXT,
        amarillas   INT,
        rojas       INT,
        PRIMARY KEY (player_id)
    )
""")

# Acumular totales por jugador (cass_rows tiene una fila por jugador+edición)
tarjetas_acum = {}
for pais, anio, apellido, nombre, player_id, goles, amarillas, rojas, partidos in cass_rows:
    pais = "Germany" if pais == "West Germany" else pais
    pid = player_id or f"{apellido}_{nombre}"
    if pid not in tarjetas_acum:
        tarjetas_acum[pid] = {
            "player_id": player_id or "",
            "nombre":    nombre    or "",
            "apellido":  apellido  or "",
            "pais":      pais      or "",
            "amarillas": 0,
            "rojas":     0,
        }
    tarjetas_acum[pid]["amarillas"] += int(amarillas or 0)
    tarjetas_acum[pid]["rojas"]     += int(rojas     or 0)

for row in tarjetas_acum.values():
    CASS.execute("""
        INSERT INTO fifa.tarjetas_por_jugador
        (player_id, nombre, apellido, pais, amarillas, rojas)
        VALUES (%s, %s, %s, %s, %s, %s)
    """, (
        row["player_id"],
        row["nombre"],
        row["apellido"],
        row["pais"],
        row["amarillas"],
        row["rojas"],
    ))




# NEO4J 


with NEO.session() as s:
    s.run("MATCH (n) DETACH DELETE n")

# Nodos Equipo
pg.execute("SELECT id_equipo, nombre, codigo FROM equipo")
with NEO.session() as s:
    for eid, nombre, codigo in pg.fetchall():
        nombre = "Germany" if nombre == "West Germany" else nombre
        s.run("CREATE (:Equipo {id:$id, nombre:$nombre, codigo:$codigo})",
              id=eid, nombre=nombre, codigo=codigo or "")

# Nodos Edicion
pg.execute("SELECT id_edicion, anio, tournament_id FROM edicion")
with NEO.session() as s:
    for eid, anio, tid in pg.fetchall():
        s.run("CREATE (:Edicion {id:$id, anio:$anio, tournament_id:$tid})",
              id=eid, anio=anio, tid=tid or "")

# Nodos Pais
pg.execute("SELECT id_pais, nombre FROM pais")
with NEO.session() as s:
    for pid, nombre in pg.fetchall():
        s.run("CREATE (:Pais {id:$id, nombre:$nombre})", id=pid, nombre=nombre)

# Relaciones GANO / FUE_SUBCAMPEON
pg.execute("""
    SELECT e.id_edicion, e.anio, ec.id_equipo, es.id_equipo
    FROM edicion e
    LEFT JOIN equipo ec ON e.campeon_id   = ec.id_equipo
    LEFT JOIN equipo es ON e.subcampeon_id = es.id_equipo
    WHERE e.campeon_id IS NOT NULL
""")
with NEO.session() as s:
    for eid, anio, camp_id, sub_id in pg.fetchall():
        s.run("""
            MATCH (eq:Equipo {id:$eid}), (ed:Edicion {anio:$anio})
            CREATE (eq)-[:GANO]->(ed)
        """, eid=camp_id, anio=anio)
        if sub_id:
            s.run("""
                MATCH (eq:Equipo {id:$eid}), (ed:Edicion {anio:$anio})
                CREATE (eq)-[:FUE_SUBCAMPEON]->(ed)
            """, eid=sub_id, anio=anio)

# Relación SEDE_EN (edicion → pais)
pg.execute("""
    SELECT eph.id_edicion, p.id_pais, ed.anio
    FROM edicion_pais_host eph
    JOIN pais p ON eph.id_pais = p.id_pais
    JOIN edicion ed ON eph.id_edicion = ed.id_edicion
""")
with NEO.session() as s:
    for eid, pid, anio in pg.fetchall():
        s.run("""
            MATCH (ed:Edicion {anio:$anio}), (p:Pais {id:$pid})
            CREATE (ed)-[:SEDE_EN]->(p)
        """, anio=anio, pid=pid)




# REDIS 


REDIS.flushdb()

# Ranking goleadores históricos
pg.execute("""
    SELECT j.nombre || ' ' || j.apellido, SUM(jee.goles)
    FROM jugador_equipo_edicion jee
    JOIN jugador j ON jee.id_jugador = j.id_jugador
    GROUP BY j.id_jugador, j.nombre, j.apellido
    HAVING SUM(jee.goles) > 0
    ORDER BY SUM(jee.goles) DESC
    LIMIT 20
""")
ranking = {nombre: str(goles) for nombre, goles in pg.fetchall()}
if ranking:
    REDIS.hset("cache:ranking_goleadores", mapping=ranking)
REDIS.expire("cache:ranking_goleadores", 3600)

# Campeones (copas ganadas)
pg.execute("""
    SELECT eq.nombre, COUNT(*) as copas
    FROM edicion e
    JOIN equipo eq ON e.campeon_id = eq.id_equipo
    GROUP BY eq.nombre
    ORDER BY copas DESC
""")
campeones = {}
for pais, copas in pg.fetchall():
    nombre = "Germany" if pais == "West Germany" else pais
    campeones[nombre] = str(int(campeones.get(nombre, 0)) + copas)
if campeones:
    REDIS.hset("cache:campeones", mapping=campeones)
REDIS.expire("cache:campeones", 3600)

# Ranking tarjetas amarillas
pg.execute("""
    SELECT j.nombre || ' ' || j.apellido, SUM(jee.amarillas)
    FROM jugador_equipo_edicion jee
    JOIN jugador j ON jee.id_jugador = j.id_jugador
    GROUP BY j.id_jugador, j.nombre, j.apellido
    HAVING SUM(jee.amarillas) > 0
    ORDER BY SUM(jee.amarillas) DESC
    LIMIT 20
""")
amarillas_rank = {nombre: str(v) for nombre, v in pg.fetchall()}
if amarillas_rank:
    REDIS.hset("cache:ranking_amarillas", mapping=amarillas_rank)
REDIS.expire("cache:ranking_amarillas", 3600)



pg.close()
PG.close()
MONGO.close()
NEO.close()


