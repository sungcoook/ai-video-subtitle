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
public class VideoTimelineDto extends BaseVo {

    @JsonSetter("timeline_start")
    private String timeline_start;

    @JsonSetter("timeline_end")
    private String timeline_end;

    @JsonSetter("timeline_title")
    private String timeline_title;

    @JsonSetter("timeline_subtitle")
    private List<String> timeline_subtitle;

    @JsonSetter("timeline_summary")
    private String timeline_summary;

    @JsonSetter("timeline_script")
    private String timeline_script;

    @JsonSetter("ko2en_timeline_title")
    private String ko2en_timeline_title;

    @JsonSetter("ko2en_timeline_subtitle")
    private List<String> ko2en_timeline_subtitle;

    @JsonSetter("ko2en_timeline_summary")
    private String ko2en_timeline_summary;

    @JsonSetter("ko2en_timeline_script")
    private String ko2en_timeline_script;
}