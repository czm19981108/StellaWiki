package example.synthetic.api;

/** Source only stand ins for annotation shapes recognized by static analyzers. */
public final class Annotations {
    private Annotations() {}

    public @interface RestController {}
    public @interface RequestMapping { String value(); }
    public @interface GetMapping { String value(); }
    public @interface PostMapping { String value(); }
    public @interface Service {}
    public @interface Mapper {}
    public @interface Select { String[] value(); }
    public @interface Insert { String[] value(); }
    public @interface KafkaListener { String topics(); }
    public @interface DubboReference { String version() default ""; }
}
