DROP TABLE IF EXISTS evento_partido    CASCADE;
DROP TABLE IF EXISTS jugador_partido   CASCADE;
DROP TABLE IF EXISTS jugador_equipo_edicion CASCADE;
DROP TABLE IF EXISTS partido_equipo    CASCADE;
DROP TABLE IF EXISTS grupo_equipo      CASCADE;
DROP TABLE IF EXISTS grupo             CASCADE;
DROP TABLE IF EXISTS partido           CASCADE;
DROP TABLE IF EXISTS estadio           CASCADE;
DROP TABLE IF EXISTS ciudad            CASCADE;
DROP TABLE IF EXISTS edicion_pais_host CASCADE;
DROP TABLE IF EXISTS edicion           CASCADE;
DROP TABLE IF EXISTS jugador           CASCADE;
DROP TABLE IF EXISTS equipo            CASCADE;
DROP TABLE IF EXISTS pais              CASCADE;
DROP TABLE IF EXISTS estadistica       CASCADE;

-- ── Entidades  ────────────────────────────────────────

CREATE TABLE pais (
    id_pais   SERIAL PRIMARY KEY,
    nombre    VARCHAR(100) NOT NULL UNIQUE,
    codigo    VARCHAR(3)
);

CREATE TABLE equipo (
    id_equipo   SERIAL PRIMARY KEY,
    id_pais     INT NOT NULL REFERENCES pais(id_pais),
    nombre      VARCHAR(100) NOT NULL,
    codigo      VARCHAR(3)
);

CREATE TABLE ciudad (
    id_ciudad   SERIAL PRIMARY KEY,
    nombre      VARCHAR(100) NOT NULL,
    id_pais     INT NOT NULL REFERENCES pais(id_pais),
    UNIQUE (nombre, id_pais)
);

CREATE TABLE estadio (
    id_estadio  SERIAL PRIMARY KEY,
    nombre      VARCHAR(150) NOT NULL,
    id_ciudad   INT NOT NULL REFERENCES ciudad(id_ciudad),
    capacidad   INT
);

CREATE TABLE edicion (
    id_edicion   SERIAL PRIMARY KEY,
    tournament_id VARCHAR(20) UNIQUE,
    anio         INT NOT NULL,
    fecha_inicio DATE,
    fecha_fin    DATE,
    campeon_id   INT REFERENCES equipo(id_equipo),
    subcampeon_id INT REFERENCES equipo(id_equipo)
);

CREATE TABLE edicion_pais_host (
    id_edicion  INT NOT NULL REFERENCES edicion(id_edicion),
    id_pais     INT NOT NULL REFERENCES pais(id_pais),
    PRIMARY KEY (id_edicion, id_pais)
);

CREATE TABLE jugador (
    id_jugador      SERIAL PRIMARY KEY,
    player_id       VARCHAR(20) UNIQUE,
    nombre          VARCHAR(100),
    apellido        VARCHAR(100),
    fecha_nacimiento DATE
);

-- ── Estructura del torneo ─────────────────────────────────────

CREATE TABLE grupo (
    id_grupo    SERIAL PRIMARY KEY,
    id_edicion  INT NOT NULL REFERENCES edicion(id_edicion),
    nombre      VARCHAR(50) NOT NULL
);

CREATE TABLE grupo_equipo (
    id_grupo    INT NOT NULL REFERENCES grupo(id_grupo),
    id_equipo   INT NOT NULL REFERENCES equipo(id_equipo),
    PRIMARY KEY (id_grupo, id_equipo)
);

CREATE TABLE partido (
    id_partido      SERIAL PRIMARY KEY,
    match_id        VARCHAR(20) UNIQUE,
    id_edicion      INT NOT NULL REFERENCES edicion(id_edicion),
    id_estadio      INT REFERENCES estadio(id_estadio),
    id_grupo        INT REFERENCES grupo(id_grupo),
    fecha           DATE,
    hora            TIME,
    fase            VARCHAR(50),
    tiempo_extra    BOOLEAN DEFAULT FALSE,
    penales         BOOLEAN DEFAULT FALSE
);

CREATE TABLE partido_equipo (
    id_partido   INT NOT NULL REFERENCES partido(id_partido),
    id_equipo    INT NOT NULL REFERENCES equipo(id_equipo),
    condicion    VARCHAR(10) NOT NULL CHECK (condicion IN ('local','visitante')),
    goles        INT DEFAULT 0,
    penales_gol  INT DEFAULT 0,
    resultado    VARCHAR(10) CHECK (resultado IN ('win','lose','draw')),
    PRIMARY KEY (id_partido, id_equipo)
);

-- ── Jugadores en el torneo ────────────────────────────────────

CREATE TABLE jugador_equipo_edicion (
    id_jugador      INT NOT NULL REFERENCES jugador(id_jugador),
    id_equipo       INT NOT NULL REFERENCES equipo(id_equipo),
    id_edicion      INT NOT NULL REFERENCES edicion(id_edicion),
    numero_camiseta INT,
    posicion        VARCHAR(50),
    goles           INT DEFAULT 0,
    asistencias     INT DEFAULT 0,
    amarillas       INT DEFAULT 0,
    rojas           INT DEFAULT 0,
    partidos_jugados INT DEFAULT 0,
    PRIMARY KEY (id_jugador, id_equipo, id_edicion)
);

CREATE TABLE jugador_partido (
    id_jugador      INT NOT NULL REFERENCES jugador(id_jugador),
    id_partido      INT NOT NULL REFERENCES partido(id_partido),
    id_equipo       INT NOT NULL REFERENCES equipo(id_equipo),
    numero_camiseta INT,
    posicion        VARCHAR(50),
    titular         BOOLEAN DEFAULT TRUE,
    PRIMARY KEY (id_jugador, id_partido)
);

CREATE TABLE evento_partido (
    id_evento   SERIAL PRIMARY KEY,
    id_partido  INT NOT NULL REFERENCES partido(id_partido),
    id_jugador  INT REFERENCES jugador(id_jugador),
    id_equipo   INT REFERENCES equipo(id_equipo),
    tipo_evento VARCHAR(30) NOT NULL,   -- 'gol', 'gol_propio', 'penal', 'amarilla', 'roja', 'segunda_amarilla'
    minuto      INT,
    minuto_adicional INT DEFAULT 0
);

CREATE INDEX idx_partido_edicion  ON partido(id_edicion);
CREATE INDEX idx_partido_equipo   ON partido_equipo(id_equipo);
CREATE INDEX idx_jee_jugador      ON jugador_equipo_edicion(id_jugador);
CREATE INDEX idx_jee_edicion      ON jugador_equipo_edicion(id_edicion);
CREATE INDEX idx_evento_partido   ON evento_partido(id_partido);
CREATE INDEX idx_evento_jugador   ON evento_partido(id_jugador);
