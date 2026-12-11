package example.synthetic.workflow;

import static example.synthetic.api.Annotations.*;

@RestController
@RequestMapping("/api/v1/requests")
public class WorkflowController {
    private final WorkflowService workflowService;

    public WorkflowController(WorkflowService workflowService) {
        this.workflowService = workflowService;
    }

    @PostMapping("/actions")
    public String process(FlowRequest request) {
        return workflowService.process(request);
    }
}
