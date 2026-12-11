import tempfile
import unittest
from pathlib import Path

from stellawiki.analyzers import RepositoryProfiler


class JavaAnalyzerTests(unittest.TestCase):
    def test_extracts_spring_layers_endpoints_and_mybatis_sql(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            (root / "pom.xml").write_text(
                """<project><modelVersion>4.0.0</modelVersion>
<modules><module>demo-app</module></modules></project>""",
                encoding="utf-8",
            )
            java = root / "demo-app/src/main/java/com/example"
            java.mkdir(parents=True)
            (java / "UserController.java").write_text(
                """package com.example;

@RestController
@RequestMapping("/api/users")
public class UserController {
    private final UserService userService;

    @GetMapping("/{id}")
    public UserDto getUser(Long id) { return null; }
}
""",
                encoding="utf-8",
            )
            (java / "UserService.java").write_text(
                """package com.example;

@Service
public class UserService {
    private final UserMapper userMapper;
}
""",
                encoding="utf-8",
            )
            (java / "UserMapper.java").write_text(
                """package com.example;

@Mapper
public interface UserMapper {
    User findById(Long id);
}
""",
                encoding="utf-8",
            )
            mapper = root / "demo-app/src/main/resources/mapper/UserMapper.xml"
            mapper.parent.mkdir(parents=True)
            mapper.write_text(
                """<mapper namespace="com.example.UserMapper">
  <select id="findById" resultType="User">
    SELECT u.* FROM user_account u JOIN audit_log a ON a.user_id = u.id
  </select>
  <update id="rename">UPDATE user_account SET name = #{name} WHERE id = #{id}</update>
</mapper>
""",
                encoding="utf-8",
            )

            profile = RepositoryProfiler().profile(root)
            analysis = profile.java_analysis

            self.assertIsNotNone(analysis)
            assert analysis is not None
            self.assertEqual(
                [
                    ("UserController", "controller", "demo-app"),
                    ("UserMapper", "mapper", "demo-app"),
                    ("UserService", "service", "demo-app"),
                ],
                [(item.name, item.kind, item.module) for item in analysis.components],
            )
            self.assertEqual(["GET"], analysis.endpoints[0].http_methods)
            self.assertEqual("/api/users/{id}", analysis.endpoints[0].path)
            self.assertEqual("getUser", analysis.endpoints[0].handler)
            self.assertEqual(8, analysis.endpoints[0].evidence.line_start)
            self.assertEqual(
                [
                    ("com.example.UserController", "calls-service", "com.example.UserService"),
                    ("com.example.UserService", "uses-mapper", "com.example.UserMapper"),
                ],
                [
                    (item.source, item.kind, item.target)
                    for item in analysis.relations if item.kind != "mybatis-statement"
                ],
            )
            self.assertEqual(2, len(analysis.sql_statements))
            self.assertEqual(["audit_log", "user_account"], analysis.sql_statements[0].tables)
            self.assertEqual("UPDATE", analysis.sql_statements[1].command)
            self.assertGreater(analysis.sql_statements[0].evidence.line_start, 0)

    def test_supports_request_mapping_method_and_multiline_annotation(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            source = root / "src/main/java/example/AdminController.java"
            source.parent.mkdir(parents=True)
            source.write_text(
                """package example;
@RestController
public class AdminController {
  @RequestMapping(
      value = "/admin",
      method = RequestMethod.POST)
  public void create() {}
}
""",
                encoding="utf-8",
            )

            analysis = RepositoryProfiler().profile(root).java_analysis

            assert analysis is not None
            self.assertEqual(["POST"], analysis.endpoints[0].http_methods)
            self.assertEqual("/admin", analysis.endpoints[0].path)
            self.assertEqual((4, 7), (
                analysis.endpoints[0].evidence.line_start,
                analysis.endpoints[0].evidence.line_end,
            ))

    def test_extracts_mybatis_annotation_sql_and_multiline_method(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            source = root / "src/main/java/com/example/IssueMapper.java"
            source.parent.mkdir(parents=True)
            source.write_text(
                """package com.example;
@Mapper
public interface IssueMapper {
  @Select("select ISSUE_STATUS_ID from is_issue where ID = #{id}")
  Long getStatusId(@Param("id") Long id);

  @Select("select * from is_field_rel " +
          "where SPACE_ID=#{spaceId} and TYPE_ID=#{typeId}")
  Map<String, Object> getIssueFieldRel(
      @Param("spaceId") Long spaceId,
      @Param("typeId") Long typeId);

  @Update({"update is_issue ", "set ISSUE_STATUS_ID=#{status} where ID=#{id}"})
  int updateStatus(@Param("id") Long id, @Param("status") Long status);
}
""",
                encoding="utf-8",
            )

            analysis = RepositoryProfiler().profile(root).java_analysis

            assert analysis is not None
            self.assertEqual(
                ["getIssueFieldRel", "getStatusId", "updateStatus"],
                [item.statement_id for item in analysis.sql_statements],
            )
            by_id = {item.statement_id: item for item in analysis.sql_statements}
            self.assertEqual(["is_issue"], by_id["getStatusId"].tables)
            self.assertEqual(["is_field_rel"], by_id["getIssueFieldRel"].tables)
            self.assertEqual("UPDATE", by_id["updateStatus"].command)
            self.assertEqual(["is_issue"], by_id["updateStatus"].tables)
            self.assertEqual((7, 11), (
                by_id["getIssueFieldRel"].evidence.line_start,
                by_id["getIssueFieldRel"].evidence.line_end,
            ))

    def test_extracts_feign_dubbo_and_message_evidence(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            resources = root / "src/main/resources"
            resources.mkdir(parents=True)
            (resources / "application.yml").write_text(
                "spring:\n  application:\n    name: order-service\n", encoding="utf-8"
            )
            java = root / "src/main/java/com/example"
            java.mkdir(parents=True)
            (java / "Clients.java").write_text(
                """package com.example;
import com.example.api.AccountFacade;
import org.apache.dubbo.config.annotation.DubboReference;

@FeignClient(name = "account-service", path = "/accounts")
interface AccountClient {
  @GetMapping("/{id}")
  Account get(Long id);
}

class OrderService {
  private AccountClient accountClient;

  @DubboReference(group = "finance", version = "1.0")
  private AccountFacade accountFacade;

  void publish() {
    kafkaTemplate.send("order-created", "payload");
    rocketMQTemplate.syncSend("order-paid:tag-a", "payload");
  }
}
""", encoding="utf-8",
            )
            (java / "Provider.java").write_text(
                """package com.example;
import com.example.api.AccountFacade;
import org.apache.dubbo.config.annotation.DubboService;
@DubboService(group = "finance", version = "1.0")
public class Provider implements AccountFacade {}
""", encoding="utf-8",
            )
            analysis = RepositoryProfiler().profile(root).java_analysis
            assert analysis is not None
            self.assertEqual("order-service", analysis.service_identities[0].name)
            self.assertEqual(("account-service", "/accounts/{id}"), (
                analysis.remote_calls[0].target_service, analysis.remote_calls[0].path,
            ))
            self.assertEqual(
                [("consumer", "com.example.api.AccountFacade"),
                 ("provider", "com.example.api.AccountFacade")],
                [(item.direction, item.interface) for item in analysis.rpc_endpoints],
            )
            self.assertEqual(
                [("kafka", "order-created"), ("rocketmq", "order-paid")],
                [(item.broker, item.destination) for item in analysis.message_endpoints],
            )
            self.assertIn(
                ("com.example.OrderService", "calls-remote-client", "com.example.AccountClient"),
                [(item.source, item.kind, item.target) for item in analysis.relations],
            )


if __name__ == "__main__":
    unittest.main()
