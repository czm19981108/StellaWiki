package example.synthetic.messaging;

import static example.synthetic.api.Annotations.*;

@Mapper
public interface TaskReceiptMapper {
    @Insert("INSERT INTO synthetic_task_receipt (event_id) VALUES (#{eventId})")
    int insertReceipt(String eventId);
}
