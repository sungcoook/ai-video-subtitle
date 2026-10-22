package daemon.com.dao;

import java.util.Date;

import lombok.Getter;
import lombok.Setter;
import lombok.ToString;

@Getter
@Setter
@ToString
public class BaseVo {

	/* 최초등록자ID */
    private String frstRgstrId;

    /* 최초등록일시 */
    private Date frstRegistDt;

    /* 최종수정자ID */
    private String lastUpdusrId;

    /* 최종수정일시 */
    private Date lastUpdtDt;

}
