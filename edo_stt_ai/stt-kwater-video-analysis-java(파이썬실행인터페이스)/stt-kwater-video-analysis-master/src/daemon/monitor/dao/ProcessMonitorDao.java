package daemon.monitor.dao;

import org.apache.ibatis.session.SqlSession;
import org.apache.ibatis.session.SqlSessionFactory;

import daemon.monitor.domain.ProcessMonitorVo;

public class ProcessMonitorDao {

    private SqlSessionFactory sqlSessionFactory = null;

    public ProcessMonitorDao(SqlSessionFactory sqlSessionFactory) {
        this.sqlSessionFactory = sqlSessionFactory;
    }

    public void insertMonitorLog(ProcessMonitorVo vo) {
    	SqlSession session = sqlSessionFactory.openSession(true);

        try {
            session.insert("ProcessMonitor.insertMonitorLog", vo);
        } finally {
            session.close();
        }
    }

}
