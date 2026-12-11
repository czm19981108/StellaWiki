import unittest

from stellawiki.cross_repository import resolve_cross_repository_calls


def repository(identifier, name, analysis):
    return {
        "id": identifier, "name": name, "snapshot_id": identifier * 10,
        "commit_id": str(identifier) * 40,
        "profile": {"java_analysis": analysis},
    }


class CrossRepositoryTests(unittest.TestCase):
    def test_resolves_feign_dubbo_and_message_edges_with_two_sided_evidence(self):
        caller = repository(1, "orders", {
            "remote_calls": [{
                "protocol": "http", "target_service": "account-service",
                "http_methods": ["GET"], "path": "/accounts/{accountId}",
                "caller": "OrderClient.get", "evidence": {"path": "OrderClient.java", "line_start": 8},
            }],
            "rpc_endpoints": [{
                "protocol": "dubbo", "direction": "consumer",
                "interface": "com.example.AccountFacade", "group": "finance",
                "version": "1.0", "symbol": "OrderService.accountFacade",
                "evidence": {"path": "OrderService.java", "line_start": 12},
            }],
            "message_endpoints": [{
                "broker": "kafka", "direction": "producer",
                "destination": "order-created", "handler": "OrderService.publish",
                "evidence": {"path": "OrderService.java", "line_start": 20},
            }],
        })
        provider = repository(2, "accounts", {
            "service_identities": [{"name": "account-service"}],
            "endpoints": [{
                "http_methods": ["GET"], "path": "/accounts/{id}",
                "controller": "AccountController", "handler": "get",
                "evidence": {"path": "AccountController.java", "line_start": 9},
            }],
            "rpc_endpoints": [{
                "protocol": "dubbo", "direction": "provider",
                "interface": "com.example.AccountFacade", "group": "finance",
                "version": "1.0", "symbol": "AccountFacadeImpl",
                "evidence": {"path": "AccountFacadeImpl.java", "line_start": 6},
            }],
            "message_endpoints": [{
                "broker": "kafka", "direction": "consumer",
                "destination": "order-created", "handler": "OrderListener.consume",
                "evidence": {"path": "OrderListener.java", "line_start": 7},
            }],
        })

        edges = resolve_cross_repository_calls([caller, provider])

        self.assertEqual(["dubbo", "http", "kafka"], [item["protocol"] for item in edges])
        self.assertTrue(all(item["match_status"] == "confirmed" for item in edges))
        self.assertTrue(all(item["caller_evidence"]["path"] for item in edges))
        self.assertTrue(all(item["callee_evidence"]["path"] for item in edges))
        self.assertEqual("dubbo-interface-group-version", edges[0]["match_rule"])

    def test_keeps_unresolved_and_marks_non_unique_dubbo_as_ambiguous(self):
        caller = repository(1, "caller", {"rpc_endpoints": [{
            "protocol": "dubbo", "direction": "consumer", "interface": "demo.Api",
            "group": "", "version": "", "symbol": "Client.api", "evidence": {"path": "Client.java"},
        }], "remote_calls": [{
            "protocol": "http", "target_service": "missing", "http_methods": ["GET"],
            "path": "/missing", "caller": "Client.missing", "evidence": {"path": "Client.java"},
        }]})
        providers = [repository(index, f"provider-{index}", {"rpc_endpoints": [{
            "protocol": "dubbo", "direction": "provider", "interface": "demo.Api",
            "group": "", "version": "", "symbol": f"Provider{index}",
            "evidence": {"path": f"Provider{index}.java"},
        }]}) for index in (2, 3)]

        edges = resolve_cross_repository_calls([caller, *providers])

        self.assertEqual(2, sum(item["match_status"] == "ambiguous" for item in edges))
        self.assertEqual(1, sum(item["match_status"] == "unresolved" for item in edges))

    def test_resolves_feign_placeholder_default_as_candidate(self):
        caller = repository(1, "ecpp-main-service", {"remote_calls": [{
            "protocol": "http",
            "target_service": "${feignclient.name.bcpp:bcpp-main-service}",
            "http_methods": ["POST"], "path": "/BQB0220",
            "caller": "BcppExtClient.queryBillSttlDt",
            "evidence": {"path": "BcppExtClient.java", "line_start": 20},
        }]})
        provider = repository(2, "bcpp", {
            "service_identities": [{"name": "bcpp-main-service"}],
            "endpoints": [{
                "http_methods": ["POST"], "path": "/BQB0220",
                "controller": "BillController", "handler": "queryBillSttlDt",
                "evidence": {"path": "BillController.java", "line_start": 30},
            }],
        })

        edges = resolve_cross_repository_calls([caller, provider])

        self.assertEqual(1, len(edges))
        self.assertEqual("candidate", edges[0]["match_status"])
        self.assertEqual("medium", edges[0]["confidence"])
        self.assertEqual(
            "feign-spring-route:spring-application-name:placeholder-default",
            edges[0]["match_rule"],
        )
        self.assertEqual(
            "${feignclient.name.bcpp:bcpp-main-service}", edges[0]["target"]
        )

    def test_duplicate_facts_do_not_create_duplicate_edge_keys(self):
        duplicate = {
            "protocol": "http", "target_service": "account-service",
            "http_methods": ["GET"], "path": "/accounts/{id}",
            "caller": "AccountClient.get",
            "evidence": {"path": "AccountClient.java", "line_start": 8},
        }
        caller = repository(1, "caller", {"remote_calls": [duplicate, {
            **duplicate,
            "evidence": {"path": "AccountClient.java", "line_start": 18},
        }]})
        provider = repository(2, "provider", {
            "service_identities": [{"name": "account-service"}],
            "endpoints": [{
                "http_methods": ["GET"], "path": "/accounts/{accountId}",
                "controller": "AccountController", "handler": "get",
                "evidence": {"path": "AccountController.java", "line_start": 9},
            }],
        })

        edges = resolve_cross_repository_calls([caller, provider])

        self.assertEqual(1, len(edges))
        self.assertEqual(1, len({item["edge_key"] for item in edges}))


if __name__ == "__main__":
    unittest.main()
