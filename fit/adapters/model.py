from dataclasses import asdict
from time import perf_counter

import httpx

from fit.domain.features import SCHEMA, Features
from fit.domain.fit import FitPolicy, FitScore
from fit.service.ports import Prediction, Unavailable


class ModelClient:
    def __init__(self, url: str, key: str, timeout: float = 0.12):
        if not 0 < timeout <= 0.2 or len(key) < 32:
            raise ValueError("model configuration")
        self.timeout = timeout
        self.client = httpx.Client(
            base_url=url,
            timeout=timeout,
            headers={"X-Model-Key": key},
            limits=httpx.Limits(max_connections=40, max_keepalive_connections=20),
            trust_env=False,
        )

    def close(self):
        self.client.close()

    def score_batch(self, rows: list[Features], version: str) -> Prediction:
        start = perf_counter()
        try:
            res = self.client.post(
                "/score",
                json={
                    "schema_id": SCHEMA,
                    "policy": FitPolicy.version,
                    "version": version,
                    "items": [asdict(x) for x in rows],
                },
            )
            if perf_counter() - start > self.timeout:
                raise Unavailable("timeout")
            if res.status_code == 409:
                raise Unavailable("incompatible")
            res.raise_for_status()
            body = res.json()
            if (
                body["version"] != version
                or body["schema_id"] != SCHEMA
                or body["policy"] != FitPolicy.version
            ):
                raise Unavailable("incompatible")
            scores = [FitScore(**s) for s in body["scores"]]
            if any(
                type(s.fit) not in (int, float)
                or type(s.risk) not in (int, float)
                or not isinstance(s.sku, str)
                for s in scores
            ):
                raise Unavailable("invalid_batch")
            return Prediction(version, scores)
        except httpx.TimeoutException as e:
            raise Unavailable("timeout") from e
        except httpx.HTTPError as e:
            raise Unavailable("model_offline") from e
        except (ValueError, TypeError, KeyError) as e:
            raise Unavailable("invalid_batch") from e
