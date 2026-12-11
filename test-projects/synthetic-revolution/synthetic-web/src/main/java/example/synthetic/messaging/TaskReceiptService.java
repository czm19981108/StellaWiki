package example.synthetic.messaging;

import static example.synthetic.api.Annotations.*;

@Service
public class TaskReceiptService {
    private final TaskReceiptMapper taskReceiptMapper;

    public TaskReceiptService(TaskReceiptMapper taskReceiptMapper) {
        this.taskReceiptMapper = taskReceiptMapper;
    }

    public void recordReceipt(String eventId) {
        taskReceiptMapper.insertReceipt(eventId);
    }
}
