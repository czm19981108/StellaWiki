package example.synthetic.workflow;

import static example.synthetic.api.Annotations.*;

@Service
public class WorkflowServiceImpl implements WorkflowService {
    private final FlowProcessor processor;
    private final WorkflowMapper workflowMapper;

    public WorkflowServiceImpl(FlowProcessor processor, WorkflowMapper workflowMapper) {
        this.processor = processor;
        this.workflowMapper = workflowMapper;
    }

    public String process(FlowRequest request) {
        FlowStatus current = FlowStatus.valueOf(
            workflowMapper.findStatus(request.getRequestId())
        );
        processor.check(current, request.getAction());
        String result = processor.advance(request);
        // Synthetic local side effect after the remote call; it does not change status.
        workflowMapper.insertActionAudit(request.getRequestId(), request.getAction().name());
        return result;
    }
}
