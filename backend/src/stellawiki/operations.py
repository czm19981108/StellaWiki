"""Runtime dependency checks shared by the API and worker."""

import os

import aio_pika
import asyncpg


def _required(name: str) -> str:
    value = os.getenv(name)
    if not value:
        raise RuntimeError(f"missing environment variable: {name}")
    return value


async def check_postgres() -> None:
    connection = await asyncpg.connect(
        host=os.getenv("POSTGRES_HOST", "12.103.47.194"),
        port=int(os.getenv("POSTGRES_PORT", "5432")),
        user=os.getenv("POSTGRES_USER", "stellawiki"),
        password=_required("POSTGRES_PASSWORD"),
        database=os.getenv("POSTGRES_DB", "stellawiki"),
        timeout=5,
    )
    try:
        await connection.fetchval("SELECT 1")
    finally:
        await connection.close()


async def connect_rabbitmq() -> aio_pika.abc.AbstractRobustConnection:
    return await aio_pika.connect_robust(
        host=os.getenv("RABBITMQ_HOST", "12.103.47.194"),
        port=int(os.getenv("RABBITMQ_PORT", "5672")),
        login=os.getenv("RABBITMQ_USER", "stellawiki"),
        password=_required("RABBITMQ_PASSWORD"),
        timeout=5,
    )


async def check_rabbitmq() -> None:
    connection = await connect_rabbitmq()
    try:
        channel = await connection.channel()
        await channel.declare_queue("stellawiki.scan", durable=True)
    finally:
        await connection.close()
