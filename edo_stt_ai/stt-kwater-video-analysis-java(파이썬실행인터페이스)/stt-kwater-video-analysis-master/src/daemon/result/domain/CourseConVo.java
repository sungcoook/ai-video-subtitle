package daemon.result.domain;

import daemon.com.dao.BaseVo;
import lombok.Getter;
import lombok.Setter;
import lombok.ToString;

@Getter
@Setter
@ToString
public class CourseConVo extends BaseVo {

    /* 과정코드 */
    private String sbjectId;

    /* 과정내용요약 */
    private String sbjectSmyCtnt;

}