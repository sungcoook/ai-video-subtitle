package daemon.result.domain;

import java.util.List;

import com.fasterxml.jackson.annotation.JsonIgnoreProperties;
import com.fasterxml.jackson.annotation.JsonSetter;

import daemon.com.dao.BaseVo;
import lombok.Getter;
import lombok.Setter;
import lombok.ToString;

@Getter @Setter
@ToString
@JsonIgnoreProperties(ignoreUnknown = true)
public class CourseDto extends BaseVo {

    @JsonSetter("tag_all_text")
    private List<String> tag_all_text;

    @JsonSetter("summary_all_text")
    private String summary_all_text;

    @JsonSetter("error_message")
    private String error_message;

    @JsonSetter("local")
    private List<VideoDto> local;

}