package daemon.result.domain;

import daemon.com.dao.BaseVo;
import lombok.Getter;
import lombok.Setter;
import lombok.ToString;

@Getter
@Setter
@ToString
public class VideoTagVo extends BaseVo {

    /* 목차코드 */
    private String cntntsId;

    /* 과목ID */
    private String sbjectId;

    /* 해쉬태그 */
    private String kwrdTagNm;

    /* 영어해쉬태그 */
    private String kwrdEnglTagNm;

}