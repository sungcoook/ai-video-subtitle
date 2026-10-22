package daemon.result.domain;

import daemon.com.dao.BaseVo;
import lombok.Getter;
import lombok.Setter;
import lombok.ToString;

@Getter
@Setter
@ToString
public class VideoTimelineImgVo extends BaseVo {

    /* 목차코드 */
    private String cntntsId;

    /* 과목ID */
    private String sbjectId;

    /* 타임라인순번 */
    private String timeLineSeq;

    /* 이미지순번 */
    private String imgSeq;

    /* 이미지파일경로 */
    private String imgFlpth;

    /* 이미지파일명 */
    private String imgflNm;

}