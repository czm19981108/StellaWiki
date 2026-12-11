package example.synthetic.schedule;

import static example.synthetic.api.Annotations.*;

@Mapper
public interface ReleaseDateMapper {
    @Select({"SELECT release_date FROM synthetic_release_schedule ",
             "WHERE release_date >= #{startDate} AND available = 1 ",
             "ORDER BY release_date ASC LIMIT 1"})
    String findNextDate(String startDate);
}
