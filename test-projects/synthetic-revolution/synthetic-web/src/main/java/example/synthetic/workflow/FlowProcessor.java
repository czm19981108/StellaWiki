package example.synthetic.workflow;

import example.synthetic.api.RemoteFlowApi;
import static example.synthetic.api.Annotations.*;

@Service
public class FlowProcessor {
    @DubboReference(version = "1.0.0")
    private RemoteFlowApi remoteFlowApi;

    public void check(FlowStatus status, FlowAction action) {
        if (status == FlowStatus.DRAFT &&
            (action == FlowAction.SUBMIT || action == FlowAction.CANCEL)) {
            return;
        }
        if (status == FlowStatus.IN_REVIEW &&
            (action == FlowAction.APPROVE || action == FlowAction.RETURN)) {
            return;
        }
        throw new IllegalArgumentException("Action is not allowed for this status");
    }

    public String advance(FlowRequest request) {
        // The provider, transition and remote persistence are outside this repository.
        return remoteFlowApi.advance(request.getRequestId(), request.getAction().name());
    }
}
