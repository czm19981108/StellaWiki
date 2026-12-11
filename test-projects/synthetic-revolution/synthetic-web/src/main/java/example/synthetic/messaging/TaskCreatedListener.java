package example.synthetic.messaging;

import static example.synthetic.api.Annotations.*;

@Service
public class TaskCreatedListener {
    private final TaskReceiptService taskReceiptService;

    public TaskCreatedListener(TaskReceiptService taskReceiptService) {
        this.taskReceiptService = taskReceiptService;
    }

    @KafkaListener(topics = "synthetic.task.created")
    public void onTaskCreated(String eventId) {
        // The producer and the full message schema are outside this repository.
        taskReceiptService.recordReceipt(eventId);
    }
}
