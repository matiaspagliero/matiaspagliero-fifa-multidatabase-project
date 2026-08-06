# TPO — Base de Datos II

## Requisitos

- Docker / Docker Compose
- Python 3.9+

## Instalación

```bash
pip3 install flask psycopg2-binary pymongo cassandra-driver neo4j redis
```

## Levantar los dockers de las distintas bases y darle tiempo a que levante todo

```bash
docker-compose up -d
sleep 35
```

## Crear las bases y las tablas

```bash
docker exec -i fifa_postgres psql -U fifa -d fifa_db < init_postgres.sql
```

## Carga de datos

```bash
python3 seed_data.py
```

## Correr la app

```bash
python3 flask_app.py
```

Entrar a http://localhost:5050

## Frenar la app

```bash
docker-compose down
```
