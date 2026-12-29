package com.machinepromoter

import android.content.Context
import androidx.room.*
import kotlinx.coroutines.flow.Flow

@Entity(tableName = "machines")
data class Machine(
    @PrimaryKey(autoGenerate = true) val id: Long = 0,
    val name: String,
    val priceText: String = "",
    val script: String,
    val caption: String,
    val createdAt: Long = System.currentTimeMillis()
)

@Entity(tableName = "drafts")
data class Draft(
    @PrimaryKey(autoGenerate = true) val id: Long = 0,
    val machineName: String,
    val caption: String,
    val videoPath: String,
    val createdAt: Long = System.currentTimeMillis(),
    val shared: Boolean = false
)

@Dao
interface MachineDao {
    @Query("SELECT * FROM machines ORDER BY createdAt DESC")
    fun observeAll(): Flow<List<Machine>>

    @Insert(onConflict = OnConflictStrategy.REPLACE)
    suspend fun insert(m: Machine): Long

    @Delete
    suspend fun delete(m: Machine)
}

@Dao
interface DraftDao {
    @Query("SELECT * FROM drafts ORDER BY createdAt DESC")
    fun observeAll(): Flow<List<Draft>>

    @Insert(onConflict = OnConflictStrategy.REPLACE)
    suspend fun insert(d: Draft): Long

    @Update
    suspend fun update(d: Draft)

    @Delete
    suspend fun delete(d: Draft)

    @Query("DELETE FROM drafts WHERE shared = 1")
    suspend fun clearShared()
}

@Database(entities = [Machine::class, Draft::class], version = 3, exportSchema = false)
abstract class MachineDb : RoomDatabase() {
    abstract fun dao(): MachineDao
    abstract fun drafts(): DraftDao

    companion object {
        @Volatile private var INSTANCE: MachineDb? = null
        fun get(c: Context): MachineDb = INSTANCE ?: synchronized(this) {
            INSTANCE ?: Room.databaseBuilder(
                c.applicationContext,
                MachineDb::class.java,
                "machines.db"
            )
                .fallbackToDestructiveMigration()
                .build()
                .also { INSTANCE = it }
        }
    }
}
