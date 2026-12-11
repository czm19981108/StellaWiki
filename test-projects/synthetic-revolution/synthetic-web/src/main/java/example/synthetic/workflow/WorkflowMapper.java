package example.synthetic.workflow;

import static example.synthetic.api.Annotations.*;

@Mapper
public interface WorkflowMapper {
    @Select("SELECT status FROM synthetic_service_request WHERE id = #{requestId}")
    String findStatus(Long requestId);

    @Insert("INSERT INTO synthetic_action_audit (request_id, action) VALUES (#{requestId}, #{action})")
    int insertActionAudit(Long requestId, String action);
}
