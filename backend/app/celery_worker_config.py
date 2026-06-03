"""Celery Worker 启动时读取全局配置中的并发数。"""

from app.services.celery_runtime_service import get_celery_worker_concurrency


def main() -> None:
    print(get_celery_worker_concurrency())


if __name__ == "__main__":
    main()
