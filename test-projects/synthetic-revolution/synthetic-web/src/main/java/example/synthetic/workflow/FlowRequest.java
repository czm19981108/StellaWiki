package example.synthetic.workflow;

public class FlowRequest {
    private final Long requestId;
    private final FlowAction action;

    public FlowRequest(Long requestId, FlowAction action) {
        this.requestId = requestId;
        this.action = action;
    }

    public Long getRequestId() { return requestId; }
    public FlowAction getAction() { return action; }
}
