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
public class VideoDto extends BaseVo {

    @JsonSetter("input_key")
    private String input_key;

    @JsonSetter("input_name")
    private String input_name;

    @JsonSetter("tag_text")
    private List<String> tag_text;

    @JsonSetter("ko2en_tag_text")
    private List<String> ko2en_tag_text;

    @JsonSetter("timestamp_script")
    private String timestamp_script;

    @JsonSetter("timestamp_script_correction")
    private String timestamp_script_correction;

    @JsonSetter("full_script")
    private String full_script;

    @JsonSetter("full_script_correction")
    private String full_script_correction;

    @JsonSetter("summary")
    private String summary;

    @JsonSetter("ko2en_timestamp_script")
    private String ko2en_timestamp_script;

    @JsonSetter("ko2en_full_script")
    private String ko2en_full_script;

    @JsonSetter("ko2en_summary")
    private String ko2en_summary;

    @JsonSetter("learning_goal")
    private String learning_goal;

    @JsonSetter("learning_contents")
    private List<String> learning_contents;

    @JsonSetter("ko2en_learning_goal")
    private String ko2en_learning_goal;

    @JsonSetter("ko2en_learning_contents")
    private List<String> ko2en_learning_contents;

    @JsonSetter("contents_text")
    private List<VideoContentDto> contents_text;

    @JsonSetter("timeline_text")
    private List<VideoTimelineDto> timeline_text;

}