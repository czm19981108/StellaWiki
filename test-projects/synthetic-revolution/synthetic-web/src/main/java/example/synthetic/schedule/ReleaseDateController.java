package example.synthetic.schedule;

import static example.synthetic.api.Annotations.*;

@RestController
@RequestMapping("/api/v1/schedules")
public class ReleaseDateController {
    private final ReleaseDateMapper releaseDateMapper;

    public ReleaseDateController(ReleaseDateMapper releaseDateMapper) {
        this.releaseDateMapper = releaseDateMapper;
    }

    @GetMapping("/next")
    public String nextAvailableDate(String startDate) {
        return releaseDateMapper.findNextDate(startDate);
    }
}
