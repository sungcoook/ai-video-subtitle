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
public class VideoContentDto extends BaseVo {

    @JsonSetter("main_title")
    private String main_title;

    @JsonSetter("subtitle")
    private List<String> subtitle;

}