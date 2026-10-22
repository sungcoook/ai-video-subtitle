package daemon.result.domain;

import daemon.com.dao.BaseVo;
import lombok.Getter;
import lombok.Setter;
import lombok.ToString;

@Getter
@Setter
@ToString
public class CourseTagVo extends BaseVo {

    /* 과정코드 */
    private String sbjectId;

    /* 해쉬태그 */
    private String kwrdTagNm;

    /* 영어해쉬태그 */
    private String kwrdEnglTagNm;

}