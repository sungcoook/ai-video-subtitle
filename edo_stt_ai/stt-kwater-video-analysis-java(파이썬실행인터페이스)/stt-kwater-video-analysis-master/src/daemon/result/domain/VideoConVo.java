package daemon.result.domain;

import daemon.com.dao.BaseVo;
import lombok.Getter;
import lombok.Setter;
import lombok.ToString;

@Getter
@Setter
@ToString
public class VideoConVo extends BaseVo {

    /* 목차코드 */
    private String cntntsId;

    /* 과목ID */
    private String sbjectId;

    /* 목차한국어스크립트 */
    private String cntntsKoreanScriptCtnt;

    /* 목차한국어스크립트교정 */
    private String cntntsKoreanScriptCrrcCtnt;

    /* 목차한국어요약 */
    private String cntntsKoreanSmyCtnt;

    /* 목차한국어자막 */
    private String cntntsKoreanCaptCtnt;

    /* 목차한국어자막교정 */
    private String cntntsKoreanCaptCrrcCtnt;

    /* 학습목표한글명 */
    private String lrnGoalKoreanNm;

    /* 학습목표한글내용 */
    private String lrnGoalKoreanCtnt;

    /* 목차영어스크립트 */
    private String cntntsEnglScriptCtnt;

    /* 목차영어요약 */
    private String cntntsEnglSmyCtnt;

    /* 목차영어자막 */
    private String cntntsEnglCaptCtnt;

    /* 학습목표영어명 */
    private String lrnGoalEnglNm;

    /* 학습목표영어내용 */
    private String lrnGoalEnglCtnt;

    /* 미리보기동영상파일경로 */
    private String prvwVidoFlpth;

    /* 미리보기동영상파일명 */
    private String prvwVidoFileNm;

}