package example.synthetic.api;

/** No provider is included; this is an explicit remote boundary. */
public interface RemoteFlowApi {
    String advance(Long requestId, String action);
}
